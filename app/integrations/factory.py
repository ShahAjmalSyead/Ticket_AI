from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.base import AIProvider
from app.integrations.gemini_client import GeminiProvider
from app.integrations.openai_client import OpenAIProvider


def create_provider(name: str, api_key: str, model: str) -> AIProvider:
    """Build one provider from a name, key and model."""
    name = name.strip().lower()
    if name == "gemini":
        return GeminiProvider(api_key, model)
    if name == "openai":
        return OpenAIProvider(api_key, model)
    raise ProviderNotConfiguredError(f"Unknown LLM provider: {name}")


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
