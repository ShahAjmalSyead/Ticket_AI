from types import SimpleNamespace

import pytest

from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.factory import build_provider
from app.integrations.gemini_client import GeminiProvider
from app.integrations.openai_client import OpenAIProvider


def settings(**overrides):
    values = {
        "llm_provider": "gemini",
        "gemini_api_key": "g-key",
        "gemini_model": "gemini-test",
        "openai_api_key": "o-key",
        "openai_model": "gpt-test",
    }
    values.update(overrides)
    return SimpleNamespace(**values)


def test_gemini_is_chosen_by_config():
    assert isinstance(build_provider(settings()), GeminiProvider)


def test_openai_is_chosen_by_config():
    provider = build_provider(settings(llm_provider="openai"))
    assert isinstance(provider, OpenAIProvider)
    assert provider.model == "gpt-test"


def test_provider_name_is_case_insensitive():
    assert isinstance(build_provider(settings(llm_provider=" OpenAI ")), OpenAIProvider)


def test_missing_key_is_rejected():
    with pytest.raises(ProviderNotConfiguredError, match="Gemini API key"):
        build_provider(settings(gemini_api_key=""))


def test_unknown_provider_is_rejected():
    with pytest.raises(ProviderNotConfiguredError, match="Unknown LLM provider"):
        build_provider(settings(llm_provider="anthropic"))
