import json
from types import SimpleNamespace

import pytest

from app.core.exceptions import AIProviderError
from app.integrations.base import TicketAnalysis
from app.integrations.gemini_client import GeminiProvider

VALID_JSON = {
    "category": "Technical",
    "priority": "Critical",
    "sentiment": "Negative",
    "summary": "The app crashes on login.",
    "requires_escalation": True,
    "suggested_response": "Thank you for reporting this. We are looking into it.",
}


def make_provider(text=None, error=None) -> GeminiProvider:
    """Builds a real GeminiProvider, but replaces the Gemini call with a fake one."""
    provider = GeminiProvider(api_key="test-key", model="gemini-2.5-flash")

    def fake_generate_content(**kwargs):
        if error is not None:
            raise error
        return SimpleNamespace(text=text)

    provider.client = SimpleNamespace(
        models=SimpleNamespace(generate_content=fake_generate_content)
    )
    return provider


def test_valid_gemini_response_is_parsed():
    provider = make_provider(text=json.dumps(VALID_JSON))

    result = provider.analyze_ticket("Login crash", "The app closes when I log in.")

    assert isinstance(result, TicketAnalysis)
    assert result.category == "Technical"
    assert result.priority == "Critical"
    assert result.requires_escalation is True


def test_non_json_response_is_rejected():
    provider = make_provider(text="Sorry, I cannot help with that.")

    with pytest.raises(AIProviderError, match="invalid response"):
        provider.analyze_ticket("Subject", "Description")


def test_empty_response_is_rejected():
    provider = make_provider(text=None)

    with pytest.raises(AIProviderError, match="invalid response"):
        provider.analyze_ticket("Subject", "Description")


def test_unknown_category_is_rejected():
    bad = {**VALID_JSON, "category": "Shipping"}
    provider = make_provider(text=json.dumps(bad))

    with pytest.raises(AIProviderError, match="invalid response"):
        provider.analyze_ticket("Subject", "Description")


def test_missing_field_is_rejected():
    incomplete = {k: v for k, v in VALID_JSON.items() if k != "summary"}
    provider = make_provider(text=json.dumps(incomplete))

    with pytest.raises(AIProviderError, match="invalid response"):
        provider.analyze_ticket("Subject", "Description")


def test_gemini_request_failure_is_wrapped_and_hides_api_key():
    provider = make_provider(error=RuntimeError("connection failed for key test-key"))

    with pytest.raises(AIProviderError) as info:
        provider.analyze_ticket("Subject", "Description")

    assert str(info.value) == "Gemini request failed"
    assert "test-key" not in str(info.value)
