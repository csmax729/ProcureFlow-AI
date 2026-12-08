"""A bounded, read-only MCP Streamable HTTP client for the agent."""

import asyncio
import re
from collections.abc import Awaitable, Callable
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.shared.exceptions import McpError
from mcp.types import CONNECTION_CLOSED

from .server import TOOL_SCOPES


class MCPCallError(RuntimeError):
    """A procurement tool call failed without exposing transport details."""


class MCPClient:
    def __init__(
        self,
        url: str,
        token_provider: Callable[[], Awaitable[str]],
        *,
        timeout_seconds: float = 2.0,
        retry_attempts: int = 1,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise ValueError("An HTTP(S) MCP endpoint is required.")
        if (
            parsed.username is not None
            or parsed.password is not None
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("The MCP endpoint must contain only its origin and path.")
        if (
            not 0 < timeout_seconds <= 30
            or type(retry_attempts) is not int
            or not 0 <= retry_attempts <= 2
        ):
            raise ValueError(
                "Use a timeout of at most 30 seconds and up to two retries."
            )
        self._url = url
        self._token_provider = token_provider
        self._timeout = timeout_seconds
        self._attempts = retry_attempts + 1
        self._transport = transport

    async def call(self, name: str, arguments: dict) -> dict:
        if name not in TOOL_SCOPES:
            raise MCPCallError(
                "The requested tool is outside the procurement read allowlist."
            )

        try:
            async with asyncio.timeout(self._timeout):
                token = await self._token_provider()
        except Exception:  # noqa: BLE001
            raise MCPCallError("Unable to obtain the MCP service credential.") from None
        if (
            not isinstance(token, str)
            or len(token) > 16_384
            or not re.fullmatch(r"[A-Za-z0-9._~+\-/=]+", token)
        ):
            raise MCPCallError("The MCP service credential is invalid.")

        for attempt in range(self._attempts):
            try:
                async with asyncio.timeout(self._timeout):
                    return await self._call_tool(name, arguments, token)
            except Exception as error:  # noqa: BLE001
                if not _retryable_transport(error):
                    raise MCPCallError(
                        "The MCP server rejected the tool call or returned an invalid result."
                    ) from None
                if attempt == self._attempts - 1:
                    raise MCPCallError(
                        "The MCP evidence service could not be reached before its deadline."
                    ) from None
                await asyncio.sleep(0.05 * (attempt + 1))

        raise AssertionError("An MCP call must execute at least one attempt.")

    async def _call_tool(self, name: str, arguments: dict, token: str) -> dict:
        headers = {"Authorization": f"Bearer {token}"}
        async with (
            httpx.AsyncClient(
                headers=headers,
                timeout=self._timeout,
                trust_env=False,
                transport=self._transport,
            ) as http,
            streamable_http_client(self._url, http_client=http) as (
                read,
                write,
                _session_id,
            ),
            ClientSession(read, write) as session,
        ):
            await session.initialize()
            result = await session.call_tool(name, arguments)
            if result.isError or result.structuredContent is None:
                raise MCPCallError("MCP tool call failed.")
            return result.structuredContent


def _retryable_transport(error: BaseException) -> bool:
    if isinstance(error, BaseExceptionGroup):
        return all(_retryable_transport(cause) for cause in error.exceptions)
    if isinstance(error, (httpx.TransportError, TimeoutError)):
        return True
    if isinstance(error, httpx.HTTPStatusError):
        return error.response.status_code in {502, 503, 504}
    return isinstance(error, McpError) and error.error.code == CONNECTION_CLOSED
