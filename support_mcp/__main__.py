"""Starts the MCP server:  python -m support_mcp

Needs MCP_SERVICE_EMAIL, MCP_SERVICE_PASSWORD and MCP_SERVER_TOKEN (see .env.example).
"""

import sys

import uvicorn

from support_mcp.backend import BackendClient
from support_mcp.config import mcp_settings
from support_mcp.server import build_app
from support_mcp.tools import SupportTools


def main() -> int:
    s = mcp_settings
    if not s.server_token:
        print("MCP_SERVER_TOKEN is not set. Set it in .env, then start the server again.", file=sys.stderr)
        return 1
    backend = BackendClient(s.backend_url, s.service_email, s.service_password, s.backend_timeout_seconds)
    app = build_app(SupportTools(backend), s.server_token, s.host, s.port)
    print(f"Support MCP server on http://{s.host}:{s.port}/mcp (read and write tools; token required)")
    uvicorn.run(app, host=s.host, port=s.port, log_level="warning")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
