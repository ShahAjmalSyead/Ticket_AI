from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.base import AIProvider
from app.integrations.gemini_client import GeminiProvider
from app.integrations.openai_client import OpenAIProvider
from app.integrations.resilience import ResilientProvider


def create_provider(name: str, api_key: str, model: str, timeout_seconds: float = 30.0) -> AIProvider:
    """Build one provider from a name, key and model."""
    name = name.strip().lower()
    if name == "gemini":
        return GeminiProvider(api_key, model, timeout_seconds=timeout_seconds)
    if name == "openai":
        return OpenAIProvider(api_key, model, timeout_seconds=timeout_seconds)
    raise ProviderNotConfiguredError(f"Unknown LLM provider: {name}")


def wrap_with_resilience(primary: AIProvider, settings) -> AIProvider:
    """Add retries, timeouts and an optional fallback provider around the primary one.

    The fallback comes from FALLBACK_LLM_PROVIDER and uses its own key from the .env settings.
    """
    fallback = None
    fallback_name = settings.fallback_llm_provider.strip().lower()
    if fallback_name and fallback_name != primary.name:
        if fallback_name == "gemini" and settings.gemini_api_key:
            fallback = create_provider(
                "gemini", settings.gemini_api_key, settings.gemini_model, settings.llm_timeout_seconds
            )
        elif fallback_name == "openai" and settings.openai_api_key:
            fallback = create_provider(
                "openai", settings.openai_api_key, settings.openai_model, settings.llm_timeout_seconds
            )
        else:
            raise ProviderNotConfiguredError(f"Fallback provider '{fallback_name}' is not configured")

    return ResilientProvider(
        primary,
        fallback=fallback,
        max_retries=settings.llm_max_retries,
        backoff_seconds=settings.llm_retry_backoff_seconds,
    )


def build_provider(settings) -> AIProvider:
    """Pick the AI provider from the .env settings (used when no saved config is active)."""
    name = settings.llm_provider.strip().lower()

    if name == "gemini":
        if not settings.gemini_api_key:
            raise ProviderNotConfiguredError("Gemini API key is not configured")
        return create_provider(name, settings.gemini_api_key, settings.gemini_model)

    if name == "openai":
        if not settings.openai_api_key:
            raise ProviderNotConfiguredError("OpenAI API key is not configured")
        return create_provider(name, settings.openai_api_key, settings.openai_model)

    raise ProviderNotConfiguredError(f"Unknown LLM provider: {settings.llm_provider}")
