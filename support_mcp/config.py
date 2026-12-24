from pydantic_settings import BaseSettings, SettingsConfigDict


class McpSettings(BaseSettings):
    """Settings for the MCP server. Read from environment variables or .env, with the MCP_ prefix."""

    # The FastAPI application the tools call. The tools never touch the database directly.
    backend_url: str = "http://127.0.0.1:8000"
    # A support agent account the server signs in as. Create it with scripts/create_staff.py.
    service_email: str = ""
    service_password: str = ""
    # Shared secret. The workflow must send it, so nothing else on this machine can call the tools.
    server_token: str = ""
    # Where the MCP server listens. Local development only: keep it on 127.0.0.1.
    host: str = "127.0.0.1"
    port: int = 8765
    backend_timeout_seconds: float = 10.0

    model_config = SettingsConfigDict(env_file=".env", env_prefix="MCP_", extra="ignore")


mcp_settings = McpSettings()
