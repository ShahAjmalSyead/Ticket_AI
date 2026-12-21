from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, event
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LLMProvider(Base):
    """An AI service that models belong to. Built-in ones are added when the table is created."""

    __tablename__ = "llm_providers"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    # Short fixed identifier, for example "openai" or "together-ai". Never changes after creation.
    slug: Mapped[str] = mapped_column(String(30), unique=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    # Which request format the service speaks: "openai", "anthropic" or "gemini".
    api_format: Mapped[str] = mapped_column(String(20))
    base_url: Mapped[str | None] = mapped_column(String(300), nullable=True)  # None = the official address
    # Optional key shared by the provider's models. Stored encrypted.
    encrypted_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_builtin: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )


# Added to every database. The page offers OpenAI, Gemini and Groq for new models.
BUILTIN_PROVIDERS = [
    {"slug": "openai", "name": "OpenAI", "api_format": "openai", "base_url": None},
    {"slug": "gemini", "name": "Gemini", "api_format": "gemini", "base_url": None},
    {"slug": "groq", "name": "Groq", "api_format": "openai", "base_url": "https://api.groq.com/openai/v1"},
    {"slug": "anthropic", "name": "Anthropic Claude", "api_format": "anthropic", "base_url": None},
]


@event.listens_for(LLMProvider.__table__, "after_create")
def _add_builtin_providers(table, connection, **_):
    connection.execute(table.insert(), [{**provider, "is_builtin": True} for provider in BUILTIN_PROVIDERS])


class LLMProviderConfig(Base):
    """A saved AI model. The API key is stored encrypted, never as plain text."""

    __tablename__ = "llm_provider_configs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(100), unique=True)
    provider: Mapped[str] = mapped_column(
        String(30), ForeignKey("llm_providers.slug", name="fk_llm_provider_configs_provider")
    )
    model: Mapped[str] = mapped_column(String(100))
    # Empty = use the provider's own address and shared key.
    base_url: Mapped[str | None] = mapped_column(String(300), nullable=True)
    encrypted_api_key: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=False)
    # At most one model is the fallback: it answers when the active one keeps failing.
    is_fallback: Mapped[bool] = mapped_column(Boolean, default=False)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )
