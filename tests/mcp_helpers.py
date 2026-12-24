"""Test stand-ins for the MCP path. The tool functions run for real; only the network hop is skipped."""

from support_mcp.backend import BackendError
from support_mcp.tools import SupportTools, ToolFailure
from app.workflows.mcp_client import ToolCallError


class AppBackend:
    """Same interface as support_mcp.backend.BackendClient, but calls the FastAPI app through the test client."""

    def __init__(self, client):
        self.client = client

    def request(self, method, path, json=None, params=None):
        response = self.client.request(method, path, json=json, params=params)
        if response.status_code >= 400:
            detail = response.json().get("detail", "") if response.content else ""
            raise BackendError(response.status_code, str(detail))
        return response.json() if response.content else None


class InProcessTools:
    """Same interface as MCPToolClient.call(name, arguments), without the HTTP connection."""

    def __init__(self, client):
        self.tools = SupportTools(AppBackend(client))
        self.calls: list[tuple[str, dict]] = []  # every call, for assertions
        # name -> an error, or a list of errors used one per call before the tool works again
        self.failures: dict[str, object] = {}

    def call(self, name: str, arguments: dict) -> dict:
        self.calls.append((name, dict(arguments)))
        planned = self.failures.get(name)
        if isinstance(planned, list) and planned:
            raise planned.pop(0)
        if isinstance(planned, ToolCallError):
            raise planned
        try:
            return getattr(self.tools, name)(**arguments)
        except ToolFailure as exc:
            raise ToolCallError(exc.code, exc.message, transient=False)
        except TypeError as exc:
            raise ToolCallError("invalid_arguments", str(exc), transient=False)
