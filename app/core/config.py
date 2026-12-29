from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    # Which AI service to use: "gemini", "openai" or "anthropic". Change it here, not in code.
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    anthropic_api_key: str = ""
    anthropic_model: str = "claude-opus-5-5"
    # Key used to encrypt saved API keys. Keep a backup: lose it and saved keys are unreadable.
    encryption_key: str = ""

    # Signs the sign-in tokens. Leave it empty in development: a random one is made at each start,
    # so everyone has to sign in again after a restart. Set it in .env to keep sessions across restarts.
    secret_key: str = ""
    access_token_hours: int = 12

    # Reliability: how long to wait for a provider, how often to retry it, and which
    # provider to switch to when it keeps failing ("" means no fallback).
    llm_timeout_seconds: float = 30.0
    llm_max_retries: int = 2
    llm_retry_backoff_seconds: float = 0.5
    fallback_llm_provider: str = ""
    # No new retry starts after this long, so timeouts and retries cannot add up to many minutes.
    llm_retry_budget_seconds: float = 45.0

    # The MCP tool server the agent workflow calls to make approved changes. The token must match
    # MCP_SERVER_TOKEN in the server's own settings.
    mcp_server_url: str = "http://127.0.0.1:8765/mcp"
    mcp_server_token: str = ""
    mcp_timeout_seconds: float = 10.0

    # Requests per minute allowed per client on the AI endpoints.
    rate_limit_per_minute: int = 30

    # Caching. Leave REDIS_URL empty to use an in-process cache instead.
    redis_url: str = ""
    cache_ttl_seconds: int = 300

    # Retrieval and embeddings.
    retrieval_top_k: int = 4
    embedding_batch_size: int = 64
    # The Gemini model that turns text into vectors, with GEMINI_API_KEY. After a change of model or size,
    # run scripts/migrate_to_chroma.py: vectors of different models cannot be compared.
    embedding_model: str = "gemini-embedding-2"
    embedding_dimensions: int = 768
    # Cosine similarity from which a passage counts as related to a question. It belongs to the model above.
    embedding_min_similarity: float = 0.56

    # The folder of ChromaDB, the vector database. A relative path starts at the project folder.
    # Only one process may use it at a time.
    chroma_path: str = "chroma_data"

    # Optional prices for models that have none in the model_prices table (see services/pricing.py),
    # e.g. {"gpt-4.1-mini": {"input_per_million": 0.4, "output_per_million": 1.6}}.
    llm_pricing_json: str = ""

    # Ignore keys this app does not use (for example the MCP_* settings for the tool server).
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")


settings = Settings()

if not settings.secret_key:
    # No key set: use a random one for this run only. Sign-in tokens stop working after a restart.
    import logging
    import secrets

    settings.secret_key = secrets.token_urlsafe(32)
    logging.getLogger(__name__).warning("SECRET_KEY is not set; sign-in tokens reset on every restart")