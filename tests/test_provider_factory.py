from types import SimpleNamespace

import pytest

from app.core.exceptions import ProviderNotConfiguredError
from app.integrations.anthropic_client import AnthropicProvider
from app.integrations.factory import build_provider, wrap_with_resilience
from app.integrations.gemini_client import GeminiProvider
from app.integrations.openai_client import OpenAIProvider


def settings(**overrides):
    values = {
        "llm_provider": "gemini",
        "gemini_api_key": "g-key",
        "gemini_model": "gemini-test",
        "openai_api_key": "o-key",
        "openai_model": "gpt-test",
        "anthropic_api_key": "a-key",
        "anthropic_model": "claude-test",
        "llm_timeout_seconds": 5.0,
        "llm_max_retries": 1,
        "llm_retry_backoff_seconds": 0.0,
        "llm_retry_budget_seconds": 45.0,
        "fallback_llm_provider": "",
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


def test_anthropic_is_chosen_by_config():
    provider = build_provider(settings(llm_provider="anthropic"))
    assert isinstance(provider, AnthropicProvider)
    assert provider.model == "claude-test"


def test_missing_anthropic_key_is_rejected():
    with pytest.raises(ProviderNotConfiguredError, match="Anthropic API key"):
        build_provider(settings(llm_provider="anthropic", anthropic_api_key=""))


def test_anthropic_can_be_the_fallback():
    config = settings(fallback_llm_provider="anthropic")
    wrapped = wrap_with_resilience(build_provider(config), config)
    assert isinstance(wrapped.fallback, AnthropicProvider)


def test_unknown_provider_is_rejected():
    with pytest.raises(ProviderNotConfiguredError, match="Unknown LLM provider"):
        build_provider(settings(llm_provider="mistral"))
