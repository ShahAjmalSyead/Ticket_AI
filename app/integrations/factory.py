from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.base import AIProvider
from app.integrations.gemini_client import GeminiProvider
from app.integrations.openai_client import OpenAIProvider


def build_provider(settings) -> AIProvider:
    """Pick the AI provider named in the config (LLM_PROVIDER in .env)."""
    name = settings.llm_provider.strip().lower()

    if name == "gemini":
        if not settings.gemini_api_key:
            raise ProviderNotConfiguredError("Gemini API key is not configured")
        return GeminiProvider(settings.gemini_api_key, settings.gemini_model)

    if name == "openai":
        if not settings.openai_api_key:
            raise ProviderNotConfiguredError("OpenAI API key is not configured")
        return OpenAIProvider(settings.openai_api_key, settings.openai_model)

    raise ProviderNotConfiguredError(f"Unknown LLM provider: {settings.llm_provider}")
