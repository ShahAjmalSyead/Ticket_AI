from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

ProviderName = Literal["gemini", "openai", "anthropic"]


class LLMConfigCreate(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    provider: ProviderName
    model: str = Field(min_length=1, max_length=100)
    api_key: str = Field(min_length=1, max_length=300)


class LLMConfigUpdate(BaseModel):
    """Every field is optional. Send an api_key only when you want to replace it."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    provider: ProviderName | None = None
    model: str | None = Field(default=None, min_length=1, max_length=100)
    api_key: str | None = Field(default=None, min_length=1, max_length=300)


class LLMConfigResponse(BaseModel):
    """What the API returns. The API key is shown only as a masked value."""

    id: int
    name: str
    provider: str
    model: str
    api_key_masked: str
    is_active: bool
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=False)
