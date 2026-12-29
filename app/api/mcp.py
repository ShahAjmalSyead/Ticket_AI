"""Staff only: which tools the MCP server offers, and whether it works."""

from fastapi import APIRouter, Depends

from app.api.access import require_staff
from app.api.agent_runs import get_tool_client
from app.schemas.workflow import MCPHealth, MCPTool
from app.mcp_client.client import MCPToolClient
from mcp_server.catalog import CATALOG

router = APIRouter(prefix="/api/mcp", tags=["mcp tools"], dependencies=[Depends(require_staff)])


@router.get("/tools", response_model=list[MCPTool])
def list_mcp_tools():
    """The tools of the MCP server, with the role they need and whether a person must approve their use.

    This only describes them. A tool cannot be called from here.
    """
    return CATALOG


@router.get("/health", response_model=MCPHealth)
def mcp_health(tools: MCPToolClient = Depends(get_tool_client)):
    """Connects to the MCP server, and lets it read from the support system. Always 200: see `status`."""
    return tools.health()
