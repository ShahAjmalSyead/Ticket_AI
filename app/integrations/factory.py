from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.anthropic_client import AnthropicProvider
from app.integrations.base import AIProvider
from app.integrations.gemini_client import GeminiProvider
from app.integrations.openai_client import OpenAIProvider
from app.integrations.resilience import ResilientProvider


# API format -> the client that speaks it. A new service only needs code here if its API is
# unlike all of these.
CLIENTS = {
    "gemini": GeminiProvider,
    "openai": OpenAIProvider,
    "anthropic": AnthropicProvider,
}


def create_provider(
    name: str,
    api_key: str,
    model: str,
    timeout_seconds: float = 30.0,
    base_url: str | None = None,
    api_format: str | None = None,
    label: str | None = None,
) -> AIProvider:
    """Build one provider. Built-in providers use the API format of the same name."""
    name = name.strip().lower()
    client = CLIENTS.get(api_format or name)
    if client is None:
        raise ProviderNotConfiguredError(f"Unknown LLM provider: {name}")
    provider = client(api_key, model, timeout_seconds=timeout_seconds, base_url=base_url)
    provider.name = name
    provider.label = label or provider.label
    return provider


# Provider name -> (label, key setting, model setting) in the .env settings.
PROVIDER_SETTINGS = {
    "gemini": ("Gemini", "gemini_api_key", "gemini_model"),
    "openai": ("OpenAI", "openai_api_key", "openai_model"),
    "anthropic": ("Anthropic", "anthropic_api_key", "anthropic_model"),
}


def default_model(name: str, settings) -> str | None:
    """The model set in .env for a built-in provider, offered as a suggestion on the page."""
    return getattr(settings, PROVIDER_SETTINGS[name][2]) if name in PROVIDER_SETTINGS else None


def _from_settings(name: str, settings, timeout_seconds: float) -> AIProvider:
    """Build a provider from its key and model in the .env settings."""
    if name not in PROVIDER_SETTINGS:
        raise ProviderNotConfiguredError(f"Unknown LLM provider: {name}")
    label, key_field, model_field = PROVIDER_SETTINGS[name]
    api_key = getattr(settings, key_field)
    if not api_key:
        raise ProviderNotConfiguredError(f"{label} API key is not configured")
    return create_provider(name, api_key, getattr(settings, model_field), timeout_seconds)


def wrap_with_resilience(primary: AIProvider, settings, fallback: AIProvider | None = None) -> AIProvider:
    """Add retries, timeouts and an optional fallback provider around the primary one.

    Without a saved fallback model, FALLBACK_LLM_PROVIDER is used with its own key from .env.
    """
    fallback_name = settings.fallback_llm_provider.strip().lower()
    if fallback is None and fallback_name and fallback_name != primary.name:
        try:
            fallback = _from_settings(fallback_name, settings, settings.llm_timeout_seconds)
        except ProviderNotConfiguredError as exc:
            raise ProviderNotConfiguredError(
                f"Fallback provider '{fallback_name}' is not configured"
            ) from exc

    return ResilientProvider(
        primary,
        fallback=fallback,
        max_retries=settings.llm_max_retries,
        backoff_seconds=settings.llm_retry_backoff_seconds,
        retry_budget_seconds=settings.llm_retry_budget_seconds,
    )


def build_provider(settings) -> AIProvider:
    """Pick the AI provider from the .env settings (used when no saved config is active)."""
    name = settings.llm_provider.strip().lower()
    if name not in PROVIDER_SETTINGS:
        raise ProviderNotConfiguredError(f"Unknown LLM provider: {settings.llm_provider}")
    return _from_settings(name, settings, settings.llm_timeout_seconds)
