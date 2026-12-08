"""Exercise a running local Compose stack with real Keycloak device sign-in."""

import argparse
import asyncio
import json
import subprocess
import sys
import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx
from pydantic import SecretStr, ValidationError
from pydantic_settings import BaseSettings, SettingsConfigDict

from procureflow.device import get_token
from procureflow.mcp_tools import MCPCallError, MCPClient
from procureflow.security import MCP_SCOPES, ServiceTokenProvider


DEVICE_CLIENT = "procureflow-ui"
DEVICE_SCOPES = "openid profile requests:read requests:submit requests:approve"
DEPARTMENT = "engineering"
REQUESTER = "employee-demo"
APPROVER = "engineering-manager"


class DemoError(RuntimeError):
    """A demonstration condition failed without revealing credentials."""


class DemoCredentials(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="PROCUREFLOW_", extra="ignore")
    mcp_client_secret: SecretStr


@dataclass(frozen=True)
class DemoConfig:
    api: str
    issuer: str
    mcp: str
    dashboard: str
    env_file: Path
    project: str | None = None


def require(condition: bool, message: str) -> None:
    if not condition:
        raise DemoError(message)


def sign_in(config: DemoConfig, username: str) -> str:
    print(
        f"Sign in as {username} using a private browser window for this account.",
        file=sys.stderr,
    )
    return get_token(config.issuer, DEVICE_CLIENT, DEVICE_SCOPES)


def wait_ready(http: httpx.Client, url: str) -> None:
    for _ in range(40):
        try:
            if http.get(url, timeout=3).status_code == 200:
                return
        except httpx.RequestError:
            pass
        time.sleep(3)
    raise DemoError(
        "A local Compose endpoint did not become ready. Check docker compose ps."
    )


def request(
    http: httpx.Client,
    method: str,
    url: str,
    token: str,
    *,
    expect: int = 200,
    body: dict | None = None,
) -> dict:
    response = http.request(
        method, url, headers={"Authorization": f"Bearer {token}"}, json=body
    )
    require(
        response.status_code == expect,
        f"{method} returned HTTP {response.status_code}, expected {expect}.",
    )
    return response.json()


def compose_command(config: DemoConfig) -> list[str]:
    command = ["docker", "compose", "--env-file", str(config.env_file)]
    if config.project:
        command.extend(("--project-name", config.project))
    return command


def deployed_model(config: DemoConfig) -> dict:
    code = (
        "import json; from procureflow.settings import Settings; settings = Settings(); "
        "print(json.dumps({'provider': settings.model_provider, 'model': settings.model_name}))"
    )
    result = subprocess.run(
        [*compose_command(config), "exec", "-T", "api", "python", "-c", code],
        check=True,
        capture_output=True,
        text=True,
    )
    return json.loads(result.stdout)


def run_demo(
    config: DemoConfig,
    login: Callable[[DemoConfig, str], str] = sign_in,
) -> dict:
    credentials = DemoCredentials(_env_file=config.env_file)
    tokens = ServiceTokenProvider(
        f"{config.issuer}/protocol/openid-connect/token",
        "procureflow-agent",
        credentials.mcp_client_secret.get_secret_value(),
        MCP_SCOPES,
    )
    tools = MCPClient(config.mcp, tokens, timeout_seconds=10)
    approved_body = {
        "request_id": f"demo-order-{uuid4().hex[:12]}",
        "message": "Purchase 2 laptops from Dell for Engineering at INR 50000 per laptop.",
    }
    rejected_body = {
        "request_id": f"demo-reject-{uuid4().hex[:12]}",
        "message": "Purchase 1 laptop from Dell for Engineering at INR 40000 per laptop.",
    }
    approved_url = f"{config.api}/v1/requests/{approved_body['request_id']}"
    rejected_url = f"{config.api}/v1/requests/{rejected_body['request_id']}"
    mcp_parts = urlsplit(config.mcp)
    mcp_health = f"{mcp_parts.scheme}://{mcp_parts.netloc}/.well-known/oauth-protected-resource{mcp_parts.path.rstrip('/')}"

    with (
        httpx.Client(timeout=httpx.Timeout(210, connect=8), trust_env=False) as http,
        asyncio.Runner() as event_loop,
    ):
        wait_ready(http, f"{config.api}/healthz")
        wait_ready(http, f"{config.dashboard}/_stcore/health")
        model = deployed_model(config)
        requester = login(config, REQUESTER)
        requester_identity = request(
            http, "GET", f"{config.api}/v1/identity", requester
        )
        require(
            requester_identity.get("username") == REQUESTER,
            "Use the demo employee account.",
        )

        def balance() -> int:
            result = event_loop.run(
                tools.call("budget_lookup", {"department": DEPARTMENT})
            )
            value = result.get("available_budget_inr")
            require(type(value) is int, "MCP did not return an Engineering budget.")
            return value

        initial_balance = balance()
        require(
            initial_balance >= 100_000,
            "The demo requires at least INR 100000 in the synthetic Engineering budget.",
        )
        ontology = event_loop.run(
            tools.call("ontology_check", {"department": DEPARTMENT})
        )
        require(
            ontology.get("department") == DEPARTMENT and bool(ontology.get("results")),
            "MCP ontology evidence is missing.",
        )

        pending = request(
            http, "POST", f"{config.api}/v1/requests", requester, body=approved_body
        )
        pending_rejection = request(
            http, "POST", f"{config.api}/v1/requests", requester, body=rejected_body
        )
        required_checks = {"supplier_lookup", "budget_lookup", "policy_search"}
        for submission in (pending, pending_rejection):
            record = submission.get("request") or {}
            require(
                submission.get("status") == "pending_approval",
                "The live model did not route the request to approval.",
            )
            require(
                record.get("approver") == APPROVER and record.get("order_id") is None,
                "The expected human gate was not reached.",
            )
            require(
                required_checks <= set(submission.get("checks", [])),
                "One of the mandatory MCP checks is missing.",
            )
            require(
                any(
                    item["source"] == "policy_search"
                    for item in submission.get("evidence", [])
                ),
                "The response has no cited policy evidence.",
            )
        require(
            pending["request"]["total_inr"] == 100_000,
            "The model extracted an unexpected procurement total.",
        )
        request(
            http,
            "POST",
            f"{approved_url}/decision",
            requester,
            expect=403,
            body={"approved": True},
        )
        require(balance() == initial_balance, "A pending request changed the budget.")

        subprocess.run([*compose_command(config), "restart", "api", "mcp"], check=True)
        wait_ready(http, f"{config.api}/healthz")
        wait_ready(http, mcp_health)
        restored = request(http, "GET", approved_url, requester)
        require(
            restored == pending,
            "The pending checkpoint or its evidence changed after restart.",
        )

        approver = login(config, APPROVER)
        approver_identity = request(http, "GET", f"{config.api}/v1/identity", approver)
        require(
            approver_identity.get("username") == APPROVER,
            "Use the assigned engineering manager account.",
        )
        rejected = request(
            http, "POST", f"{rejected_url}/decision", approver, body={"approved": False}
        )
        require(
            rejected.get("status") == "rejected"
            and rejected["request"]["order_id"] is None,
            "Human rejection did not terminate safely.",
        )
        require(
            balance() == initial_balance, "The rejected request changed the budget."
        )
        ordered = request(
            http, "POST", f"{approved_url}/decision", approver, body={"approved": True}
        )
        final = ordered["request"]
        require(
            ordered.get("status") == "ordered" and bool(final["order_id"]),
            "Approval did not create a simulated order.",
        )
        repeated = request(
            http, "POST", f"{approved_url}/decision", approver, body={"approved": True}
        )
        require(
            repeated == ordered, "Approval replay changed the order or its audit trail."
        )
        replay = request(
            http, "POST", f"{config.api}/v1/requests", requester, body=approved_body
        )
        require(replay == ordered, "Intake replay changed the completed record.")
        deduction = initial_balance - balance()
        require(
            deduction == final["total_inr"],
            "The budget debit differs from the order total.",
        )
        require(
            http.get(config.dashboard, follow_redirects=True).status_code == 200,
            "Streamlit did not serve the dashboard.",
        )

    return {
        "verification": "authenticated_compose_live_model",
        "recorded_at_utc": datetime.now(UTC).isoformat(),
        "model": model,
        "request_id": approved_body["request_id"],
        "order_id": final["order_id"],
        "rejected_request_id": rejected_body["request_id"],
        "budget_debit_inr": deduction,
        "requester_approval_denied": True,
        "rejection_created_order": False,
        "pending_checkpoint_restored": True,
        "intake_and_approval_replay_verified": True,
        "mcp_checks": pending["checks"],
        "policy_citations": sorted(
            {
                item["citation_id"]
                for item in pending["evidence"]
                if item["source"] == "policy_search"
            }
        ),
        "ontology_citations": sorted(
            {item["citation_id"] for item in ontology["results"]}
        ),
        "explanation_source": pending.get("explanation_source"),
        "audit_events": [item["event"] for item in final["audit_events"]],
        "dashboard_http_status": 200,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--api", default="http://127.0.0.1:8000")
    parser.add_argument("--issuer", default="http://localhost:8080/realms/procureflow")
    parser.add_argument("--mcp", default="http://127.0.0.1:8001/mcp")
    parser.add_argument("--dashboard", default="http://127.0.0.1:8501")
    parser.add_argument("--env-file", type=Path, default=Path(".env"))
    parser.add_argument(
        "--project",
        help="Compose project name when the stack was started with --project-name",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="Optional path for the secret-free JSON evidence report",
    )
    args = parser.parse_args()
    config = DemoConfig(
        args.api.rstrip("/"),
        args.issuer.rstrip("/"),
        args.mcp,
        args.dashboard,
        args.env_file,
        args.project,
    )
    try:
        report = run_demo(config)
        content = json.dumps(report, indent=2) + "\n"
        if args.output:
            args.output.write_text(content, encoding="utf-8")
    except DemoError as error:
        print(str(error), file=sys.stderr)
        return 1
    except ValidationError:
        print(
            "Configure PROCUREFLOW_MCP_CLIENT_SECRET in the selected Compose env file.",
            file=sys.stderr,
        )
        return 1
    except (
        httpx.HTTPError,
        MCPCallError,
        KeyError,
        ValueError,
        OSError,
        subprocess.CalledProcessError,
    ):
        print(
            "The local authenticated demo could not finish. Check Compose health, device sign-in and model availability.",
            file=sys.stderr,
        )
        return 1
    print(content, end="")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
