import json
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa

from procureflow.agent import AgentRunner
from procureflow.security import OIDCVerifier
from procureflow.webapi import MAX_REQUEST_BODY_BYTES, build_api
from procureflow.workflow import ProcureFlow


ISSUER = "https://issuer.example/realms/procureflow"
AUDIENCE = "procureflow-api"
REQUESTER = "procurement-requester"
APPROVER = "procurement-approver"
REQUEST_BODY = {"request_id": "api-laptops", "message": "20 Dell laptops for Engineering at INR 75000 each"}


class ScriptedModel:
    async def extract(self, message: str) -> dict:
        return {"department": "engineering", "supplier": "dell", "item": "Laptop", "quantity": 20, "unit_price_inr": 75_000}

    async def plan(self, purchase: dict) -> dict:
        return {"checks": ["policy_search"]}

    async def explain(self, record: dict, evidence: list[dict]) -> dict:
        return {"references": []}


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


def bearer(signing_key, username: str, role: str, scope: str, **overrides) -> dict[str, str]:
    now = int(time.time())
    claims = {
        "sub": f"sub-{username}", "preferred_username": username, "iss": ISSUER, "aud": AUDIENCE,
        "iat": now, "exp": now + 120, "typ": "Bearer", "azp": "procureflow-ui", "scope": scope,
        "realm_access": {"roles": [role]},
    }
    token = jwt.encode({**claims, **overrides}, signing_key, algorithm="RS256")
    return {"Authorization": f"Bearer {token}"}


def client_for(signing_key):
    verifier = OIDCVerifier(
        ISSUER, AUDIENCE, f"{ISSUER}/certs", allowed_client_id="procureflow-ui",
        resolve_key=lambda _: signing_key.public_key(),
    )
    workflow = ProcureFlow()
    runner = AgentRunner(ScriptedModel(), workflow)
    app = build_api(f"{ISSUER}/auth", f"{ISSUER}/token", runner=runner, verifier=verifier)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://api.test"), workflow


@pytest.mark.asyncio
async def test_signed_token_and_independent_human_approval(signing_key):
    requester = bearer(signing_key, "employee-demo", REQUESTER, "requests:read requests:submit")
    approver = bearer(signing_key, "finance-director", APPROVER, "requests:read requests:approve")
    other = bearer(signing_key, "engineering-manager", APPROVER, "requests:read requests:approve")
    read_only = bearer(signing_key, "finance-director", APPROVER, "requests:read")
    impostor = bearer(signing_key, "employee-demo", REQUESTER, "requests:approve")
    client, workflow = client_for(signing_key)
    async with client:
        submit = await client.post("/v1/requests", json=REQUEST_BODY, headers=requester)
        assert submit.status_code == 200, submit.text
        assert submit.json()["status"] == "pending_approval"
        assert submit.json()["request"]["order_id"] is None
        target = "/v1/requests/api-laptops"
        assert (await client.get(target, headers=other)).status_code == 404
        assert (await client.get(target, headers=approver)).status_code == 200
        decision_target = f"{target}/decision"
        for credentials in (other, read_only, impostor):
            denied = await client.post(decision_target, json={"approved": True}, headers=credentials)
            assert denied.status_code == 403
        forged_actor = await client.post(
            decision_target, json={"approved": True, "actor": "finance-director"}, headers=approver,
        )
        assert forged_actor.status_code == 422
        before = await client.get(target, headers=requester)
        assert before.json()["request"]["order_id"] is None
        approved = await client.post(decision_target, json={"approved": True}, headers=approver)
        assert approved.status_code == 200, approved.text
        assert approved.json()["request"]["order_id"] == "po-api-laptops"
        retry = await client.post(decision_target, json={"approved": True}, headers=approver)
        assert retry.json() == approved.json()
        assert workflow.available_budget("engineering") == 500_000


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_claim", [
    {"aud": "procureflow-mcp"}, {"iss": "https://another.example"}, {"exp": 1}, {"typ": "ID"},
    {"azp": "other-oauth-client"}, {"azp": None}, {"sub": ""},
])
async def test_invalid_jwt_claim_is_denied(signing_key, invalid_claim):
    client, _ = client_for(signing_key)
    async with client:
        headers = bearer(signing_key, "employee-demo", REQUESTER, "requests:submit", **invalid_claim)
        assert (await client.post("/v1/requests", json=REQUEST_BODY, headers=headers)).status_code == 401


@pytest.mark.asyncio
async def test_absent_and_wrong_signature_credentials_are_denied(signing_key):
    client, _ = client_for(signing_key)
    untrusted_key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    async with client:
        assert (await client.get("/v1/identity")).status_code == 401
        headers = bearer(untrusted_key, "employee-demo", REQUESTER, "requests:submit")
        assert (await client.get("/v1/identity", headers=headers)).status_code == 401


@pytest.mark.asyncio
async def test_body_limit_stops_reading_chunked_oversized_requests(signing_key):
    async def large_body():
        yield b"x" * MAX_REQUEST_BODY_BYTES
        yield b"x"
        raise AssertionError("The oversized request was read beyond the configured limit.")

    client, _ = client_for(signing_key)
    async with client:
        response = await client.post("/v1/requests", content=large_body())
        assert response.status_code == 413
        assert response.json() == {"detail": "The request body is too large."}


@pytest.mark.asyncio
async def test_validation_errors_redact_input_and_allow_escaped_unicode(signing_key):
    headers = bearer(signing_key, "employee-demo", REQUESTER, "requests:submit")
    marker = "sensitive-input-marker"
    client, _ = client_for(signing_key)
    async with client:
        rejected = await client.post(
            "/v1/requests", json={**REQUEST_BODY, "extra": marker}, headers=headers,
        )
        assert rejected.status_code == 422
        assert marker not in rejected.text
        accepted = await client.post(
            "/v1/requests",
            content=json.dumps({**REQUEST_BODY, "message": "\U0001f4bb" * 4000}, ensure_ascii=True),
            headers={**headers, "Content-Type": "application/json"},
        )
        assert accepted.status_code == 200
