"""Calls the MCP tool server from the workflow. Each call opens a connection, makes one tool call and closes it.

Only the tools in the catalog can be called, and each call has a timeout. A failure is reported as a
ToolCallError that says whether trying again could help (transient) or not (a refusal from the server).
"""

import asyncio
import json
import re
import time
from collections.abc import Awaitable, Callable
from datetime import timedelta

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult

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

    def call(self, name: str, arguments: dict) -> dict | list:
        """Calls one tool and returns its result (a list for list_tickets). Raises ToolCallError on any failure."""
        if name not in BY_NAME:
            raise ToolCallError("unknown_tool", f"{name} is not a tool on the support server", transient=False)
        result = self._connect(name, lambda session: session.call_tool(name, arguments))
        _raise_for_error(result)
        try:
            answer = _answer(result)
        except json.JSONDecodeError:
            answer = None
        if not isinstance(answer, dict | list):
            raise ToolCallError("bad_response", "The tool server returned an unreadable answer", transient=False)
        return answer

    def health(self) -> dict:
        """Whether the server answers, offers every tool, and can itself reach the support system. Never raises."""
        started = time.perf_counter()
        connected, missing, error = False, [], None

        async def check(session: ClientSession) -> tuple[set[str], CallToolResult]:
            offered = {tool.name for tool in (await session.list_tools()).tools}
            return offered, await session.call_tool("list_tickets", {"limit": 1})

        try:
            offered, read = self._connect("The health check", check)
            connected, missing = True, sorted(BY_NAME.keys() - offered)
            _raise_for_error(read)
        except ToolCallError as exc:
            error = exc.code
        return {
            "status": "problem" if error or missing else "ok",
            "connected": connected,
            "support_system": connected and error is None,
            "missing_tools": missing,
            "latency_ms": round((time.perf_counter() - started) * 1000, 1),
            "error": error,
        }

    def _connect(self, name: str, work: Callable[[ClientSession], Awaitable]):
        """Open a connection, do the work, and close it. `name` is only used in the error text."""
        if not self.token:
            raise ToolCallError("not_configured", "MCP_SERVER_TOKEN is not set", transient=False)
        return asyncio.run(self._run(name, work))

    async def _run(self, name: str, work: Callable[[ClientSession], Awaitable]):
        headers = {"Authorization": f"Bearer {self.token}"}
        try:
            async with asyncio.timeout(self.timeout):
                http = httpx.AsyncClient(headers=headers, timeout=self.timeout)
                async with http, streamable_http_client(self.url, http_client=http) as (read, write, _):
                    async with ClientSession(read, write, read_timeout_seconds=timedelta(seconds=self.timeout)) as session:
                        await session.initialize()
                        return await work(session)
        except TimeoutError:
            raise ToolCallError("timeout", f"{name} did not answer in {self.timeout:g} seconds", transient=True)
        except Exception:
            # The server is down or unreachable. The message does not include the URL or the token.
            raise ToolCallError("unavailable", "The support tool server could not be reached", transient=True)


def _text(result: CallToolResult) -> str:
    return result.content[0].text if result.content and hasattr(result.content[0], "text") else ""


def _answer(result: CallToolResult):
    # The SDK sends a list as {"result": [...]}. Its text form is one block for each item, so it is not used.
    structured = result.structuredContent
    if structured is not None:
        return structured["result"] if structured.keys() == {"result"} else structured
    return json.loads(_text(result))


def _raise_for_error(result: CallToolResult) -> None:
    if not result.isError:
        return
    text = _text(result)
    # The SDK adds "Error executing tool NAME: " in front of a tool's own "code: message" text.
    match = re.match(r"^(?:Error executing tool \S+: )?([a-z_][a-z0-9_]*): (.*)$", text, re.DOTALL)
    if match:
        code = match.group(1)
        raise ToolCallError(code, match.group(2), transient=code in TRANSIENT_CODES)
    raise ToolCallError("tool_error", text or "The tool refused the request", transient=False)
