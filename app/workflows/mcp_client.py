"""Calls the MCP tool server from the workflow. Each call opens a connection, makes one tool call and closes it.

Only the tools in the catalog can be called, and each call has a timeout. A failure is reported as a
ToolCallError that says whether trying again could help (transient) or not (a refusal from the server).
"""

import asyncio
import json
import re
from datetime import timedelta

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from support_mcp.catalog import BY_NAME

# Problems between the tool server and the support system that may pass by themselves.
TRANSIENT_CODES = {"backend_502", "backend_503", "backend_504"}


class ToolCallError(Exception):
    def __init__(self, code: str, message: str, transient: bool):
        self.code = code
        self.message = message
        self.transient = transient  # True: a retry may succeed (timeout, server down)
        super().__init__(f"{code}: {message}")


class MCPToolClient:
    def __init__(self, url: str, token: str, timeout_seconds: float):
        self.url = url
        self.token = token
        self.timeout = timeout_seconds

    def call(self, name: str, arguments: dict) -> dict:
        """Calls one tool and returns its result. Raises ToolCallError on any failure."""
        if name not in BY_NAME:
            raise ToolCallError("unknown_tool", f"{name} is not a tool on the support server", transient=False)
        if not self.token:
            raise ToolCallError("not_configured", "MCP_SERVER_TOKEN is not set", transient=False)
        return asyncio.run(self._call(name, arguments))

    async def _call(self, name: str, arguments: dict) -> dict:
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            async with asyncio.timeout(self.timeout):
                http = httpx.AsyncClient(headers=headers, timeout=self.timeout)
                async with http, streamable_http_client(self.url, http_client=http) as (read, write, _):
                    async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=self.timeout)) as session:
                        await session.initialize()
                        result = await session.call_tool(name, arguments)
        except TimeoutError:
            raise ToolCallError("timeout", f"{name} did not answer in {self.timeout:g} seconds", transient=True)
        except Exception:
            # The server is down or unreachable. The message does not include the URL or the token.
            raise ToolCallError("unavailable", "The support tool server could not be reached", transient=True)

        text = result.content[0].text if result.content and hasattr(result.content[0], "text") else ""
        if result.isError:
            # The SDK adds "Error executing tool NAME: " in front of a tool's own "code: message" text.
            match = re.match(r"^(?:Error executing tool \S+: )?([a-z_][a-z0-9_]*): (.*)$", text, re.DOTALL)
            if match:
                code = match.group(1)
                raise ToolCallError(code, match.group(2), transient=code in TRANSIENT_CODES)
            raise ToolCallError("tool_error", text or "The tool refused the request", transient=False)
        try:
            return json.loads(text)
        except json.JSONDecodeError:
            raise ToolCallError("bad_response", "The tool server returned an unreadable answer", transient=False)
