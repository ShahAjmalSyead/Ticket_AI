# MCP tool server

A separate program that offers the agent workflow a fixed list of tools. It has no database access: every tool calls
the backend API with a service account, so the backend checks the permissions again.

Start it from the project folder, while the backend is running:

```powershell
.venv\Scripts\python.exe -m mcp_server
```

It needs `MCP_SERVICE_EMAIL`, `MCP_SERVICE_PASSWORD` and `MCP_SERVER_TOKEN` in `.env`.

To add a tool, describe it in `catalog.py` and write it in `tools.py`. The full setup, the tools and their arguments are
in [Agent workflow](../docs/16-agent-workflow.md).
