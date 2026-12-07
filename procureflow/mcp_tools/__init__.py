"""Scoped MCP tools and their Streamable HTTP client."""

from .client import MCPCallError, MCPClient
from .server import TOOL_SCOPES, build_mcp

__all__ = ["TOOL_SCOPES", "MCPCallError", "MCPClient", "build_mcp"]
