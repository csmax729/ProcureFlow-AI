"""OIDC access-token validation and OAuth service credentials."""

import asyncio
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import httpx
import jwt

from .workflow import InvalidRequest, validate_slug


API_SCOPES = {
    "requests:read": "Read procurement requests visible to your role",
    "requests:submit": "Submit a synthetic procurement request",
    "requests:approve": "Decide an assigned procurement request",
}
MCP_SCOPES = ("supplier:read", "finance:read", "policy:read", "procurement:read", "ontology:read")


class AuthError(RuntimeError):
    """A credential could not be issued or verified."""


@dataclass(frozen=True)
class Principal:
    subject: str
    username: str
    roles: frozenset[str]
    scopes: frozenset[str]
    client_id: str | None = None


class OIDCVerifier:
    """Verify signed access tokens for a configured issuer, audience and client."""

    def __init__(
        self, issuer: str, audience: str, jwks_url: str, *,
        allowed_client_id: str | None = None,
        resolve_key: Callable[[str], Any] | None = None,
    ) -> None:
        self._issuer = issuer.rstrip("/")
        self._audience = audience
        self._allowed_client_id = allowed_client_id
        jwks = jwt.PyJWKClient(jwks_url, timeout=3, lifespan=300)
        self._resolve_key = resolve_key if resolve_key is not None else jwks.get_signing_key_from_jwt

    async def verify(self, token: str) -> Principal:
        if not token or len(token) > 16_384:
            raise AuthError("Invalid OAuth access token.")
        return await asyncio.to_thread(self._verify, token)

    def _verify(self, token: str) -> Principal:
        try:
            header = jwt.get_unverified_header(token)
            if header.get("alg") != "RS256":
                raise ValueError("Unsupported signing algorithm")
            claims = jwt.decode(
                token, self._resolve_key(token), algorithms=["RS256"], audience=self._audience,
                issuer=self._issuer, options={"require": ["exp", "iat", "iss", "aud", "sub"]},
            )
            if claims.get("typ") != "Bearer" and header.get("typ", "").lower() != "at+jwt":
                raise ValueError("Expected an OAuth access token")
            client = claims.get("azp") or claims.get("client_id")
            if self._allowed_client_id is not None and client != self._allowed_client_id:
                raise ValueError("Access token belongs to another OAuth client")
            if not claims["sub"] or (client is not None and not isinstance(client, str)):
                raise ValueError("Invalid subject or client claim")
            username = claims.get("preferred_username") or client
            validate_slug(username, "principal")
            role_claim = claims.get("realm_access", {}).get("roles", [])
            scopes = claims.get("scope", "")
            if not isinstance(scopes, str) or not isinstance(role_claim, list):
                raise TypeError("Invalid role or scope claim")
            roles = frozenset(role for role in role_claim if isinstance(role, str))
            return Principal(claims["sub"], username, roles, frozenset(scopes.split()), client)
        except (jwt.PyJWTError, OSError, ValueError, TypeError, AttributeError, InvalidRequest) as error:
            raise AuthError("Invalid OAuth access token.") from error


class ServiceTokenProvider:
    """Cache a short-lived client-credentials token used only at the MCP boundary."""

    def __init__(self, token_url: str, client_id: str, client_secret: str, scopes: tuple[str, ...]) -> None:
        self._url = token_url
        self._auth = httpx.BasicAuth(client_id, client_secret)
        self._scope = " ".join(scopes)
        self._lock = asyncio.Lock()
        self._value = ""
        self._refresh_at = 0.0

    async def __call__(self) -> str:
        async with self._lock:
            if time.monotonic() >= self._refresh_at:
                await self._refresh()
            return self._value

    async def _refresh(self) -> None:
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                response = await client.post(
                    self._url, auth=self._auth,
                    data={"grant_type": "client_credentials", "scope": self._scope},
                )
                response.raise_for_status()
            body = response.json()
            value = body["access_token"]
            lifetime = float(body["expires_in"])
            if not isinstance(value, str) or not value or not 0 < lifetime <= 86_400:
                raise ValueError("Invalid token response")
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as error:
            raise AuthError("OAuth service credentials are temporarily unavailable.") from error
        self._value = value
        self._refresh_at = time.monotonic() + max(0, lifetime - 20)
