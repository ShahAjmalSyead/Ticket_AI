import ipaddress
from datetime import datetime
from typing import Annotated, Literal
from urllib.parse import urlsplit

from pydantic import AfterValidator, BaseModel, StringConstraints

ApiFormat = Literal["openai", "anthropic", "gemini"]

# Pasted values often carry spaces or a line break, which would make a correct key or model fail.
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Slug = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=30)]
ModelId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ApiKey = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)]


def _ip(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def clean_base_url(value: str) -> str:
    """Check an API address and drop the endpoint path, which the app adds itself. "" means none."""
    value = value.strip().rstrip("/")
    if not value:
        return ""
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        parts.port  # raises ValueError for an invalid port
    except ValueError:
        raise ValueError("The base URL is not a valid web address")
    if parts.scheme not in ("http", "https") or not host:
        raise ValueError("The base URL must start with https://")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ValueError("The base URL must not contain a login, '?' or '#'")
    ip = _ip(host)
    if ip is not None and ip.is_link_local:  # cloud servers expose their own secrets there
        raise ValueError("The base URL is not an allowed address")
    is_local = host == "localhost" or host.endswith(".localhost") or (ip is not None and ip.is_private)
    if parts.scheme == "http" and not is_local:
        raise ValueError("The base URL must use https://, so the API key is not sent unprotected")
    for endpoint in ("/chat/completions", "/v1/messages"):
        value = value.removesuffix(endpoint)
    return value


BaseUrl = Annotated[str, StringConstraints(max_length=300), AfterValidator(clean_base_url)]


class LLMConfigCreate(BaseModel):
    """A model to save. Leave api_key and base_url out to use the provider's."""

    name: Name
    provider: Slug
    model: ModelId
    api_key: ApiKey | None = None
    base_url: BaseUrl | None = None


class LLMConfigUpdate(BaseModel):
    """Every field is optional. Send an api_key only to replace it, and base_url "" to remove it."""

    name: Name | None = None
    provider: Slug | None = None
    model: ModelId | None = None
    api_key: ApiKey | None = None
    base_url: BaseUrl | None = None


class LLMConfigResponse(BaseModel):
    """What the API returns. The API key is shown only as a masked value."""

    id: int
    name: str
    provider: str
    provider_name: str
    model: str
    base_url: str | None
    api_key_masked: str | None
    # Where the key comes from: saved with this model, shared by its provider, or no key.
    key_source: Literal["model", "provider", "none"]
    is_active: bool
    is_fallback: bool
    created_at: datetime
    updated_at: datetime


class LLMProviderCreate(BaseModel):
    """A new provider, optionally with its first model."""

    name: Name
    api_format: ApiFormat = "openai"
    base_url: BaseUrl | None = None
    api_key: ApiKey | None = None
    model: ModelId | None = None
    model_name: Name | None = None


class LLMProviderUpdate(BaseModel):
    """Every field is optional. The API format cannot change after creation."""

    name: Name | None = None
    base_url: BaseUrl | None = None
    api_key: ApiKey | None = None


class LLMProviderResponse(BaseModel):
    id: int
    slug: str
    name: str
    api_format: ApiFormat
    base_url: str | None
    api_key_masked: str | None
    is_builtin: bool
    suggested_model: str | None
    available_models: list[str]  # offered before a key is entered
    models: list[LLMConfigResponse]


class ModelListRequest(BaseModel):
    """The key is sent in the body, never in the address. Leave it out to use the provider's saved key."""

    api_key: ApiKey | None = None


class ModelListResponse(BaseModel):
    models: list[str]
    live: bool  # True: read from the provider with this key. False: the starting list
    message: str | None = None  # why the provider's own list could not be read


class ConnectionTestRequest(BaseModel):
    """What to try. Nothing is saved.

    config_id: start from a saved model; any other field replaces the saved value.
    provider: use a saved provider. api_format: try a provider that is not saved yet.
    """

    config_id: int | None = None
    provider: Slug | None = None
    provider_name: Name | None = None
    api_format: ApiFormat | None = None
    model: ModelId | None = None
    api_key: ApiKey | None = None
    base_url: BaseUrl | None = None


class ConnectionTestResponse(BaseModel):
    ok: bool
    message: str
    latency_ms: int
