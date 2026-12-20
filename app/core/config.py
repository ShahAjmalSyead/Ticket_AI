from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    database_url: str
    # Which AI service to use: "gemini" or "openai". Change it here, not in code.
    llm_provider: str = "gemini"
    gemini_api_key: str = ""
    gemini_model: str = "gemini-3.5-flash-lite"
    openai_api_key: str = ""
    openai_model: str = "gpt-4.1-mini"
    # Key used to encrypt saved API keys. Keep a backup: lose it and saved keys are unreadable.
    encryption_key: str = ""

    model_config = SettingsConfigDict(env_file=".env")


settings = Settings()