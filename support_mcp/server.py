"""The MCP server: exposes the support tools over HTTP, and only to callers that send the shared token."""

import hmac
import json

from mcp.server.fastmcp import FastMCP
from mcp.types import ToolAnnotations

from support_mcp.catalog import CATALOG
from support_mcp.tools import SupportTools

SERVER_NAME = "support-tools"
MCP_PATH = "/mcp"


def build_mcp(tools: SupportTools, host: str = "127.0.0.1", port: int = 8765) -> FastMCP:
    """Registers exactly the tools in the catalog, each with its read-only or write annotation."""
    mcp = FastMCP(SERVER_NAME, host=host, port=port, streamable_http_path=MCP_PATH)
    for spec in CATALOG:
        mcp.add_tool(
            getattr(tools, spec.name),
            name=spec.name,
            description=spec.purpose,
            annotations=ToolAnnotations(
                title=spec.name,
                readOnlyHint=spec.read_only,
                destructiveHint=not spec.read_only,
                idempotentHint=spec.retryable,
                openWorldHint=False,
            ),
        )
    return mcp


class BearerTokenAuth:
    """An ASGI wrapper: every HTTP request must send 'Authorization: Bearer <token>'."""

    def __init__(self, app, token: str):
        self.app = app
        self._expected = f"Bearer {token}".encode()

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            supplied = dict(scope["headers"]).get(b"authorization", b"")
            if not hmac.compare_digest(supplied, self._expected):
                body = json.dumps({"detail": "The MCP server needs the correct token"}).encode()
                await send({
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json"), (b"www-authenticate", b"Bearer")],
                })
                await send({"type": "http.response.body", "body": body})
                return
        await self.app(scope, receive, send)


def build_app(tools: SupportTools, token: str, host: str = "127.0.0.1", port: int = 8765):
    """The HTTP application to run. Refuses to build without a token, so the tools are never open."""
    if not token:
        raise ValueError("MCP_SERVER_TOKEN is not set. The MCP server will not start without it.")
    return BearerTokenAuth(build_mcp(tools, host, port).streamable_http_app(), token)
