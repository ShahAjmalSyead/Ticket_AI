from types import SimpleNamespace

import pytest
from google.genai import errors

from app.core.exceptions import AIProviderError
from app.integrations.base import ChatMessage, ToolCall, ToolSpec
from app.integrations.gemini_client import GeminiProvider

LOOKUP = ToolSpec(
    name="lookup_ticket",
    description="Look up a ticket",
    parameters={"type": "object", "properties": {"ticket_id": {"type": "integer"}}},
)


def make_provider(parts=None, error=None, calls=None) -> GeminiProvider:
    """Builds a real GeminiProvider, but replaces the Gemini call with a fake one."""
    provider = GeminiProvider(api_key="test-key", model="gemini-test")

    def fake_generate_content(**kwargs):
        if calls is not None:
            calls.append(kwargs)
        if error is not None:
            raise error
        content = SimpleNamespace(parts=parts or [])
        return SimpleNamespace(candidates=[SimpleNamespace(content=content)])

    provider.client = SimpleNamespace(
        models=SimpleNamespace(generate_content=fake_generate_content)
    )
    return provider


def test_text_reply_is_returned():
    provider = make_provider(parts=[SimpleNamespace(text='{"a": 1}', function_call=None)])

    turn = provider.chat([ChatMessage(role="user", content="hi")], [])

    assert turn.text == '{"a": 1}'
    assert turn.tool_calls == []


def test_function_call_is_returned_as_tool_call():
    call = SimpleNamespace(name="lookup_ticket", args={"ticket_id": 7}, id=None)
    provider = make_provider(parts=[SimpleNamespace(text=None, function_call=call)])

    turn = provider.chat([ChatMessage(role="user", content="hi")], [LOOKUP])

    assert turn.text is None
    assert turn.tool_calls == [ToolCall(name="lookup_ticket", arguments={"ticket_id": 7})]


def test_tools_are_sent_to_gemini():
    calls: list[dict] = []
    provider = make_provider(parts=[SimpleNamespace(text="ok", function_call=None)], calls=calls)

    provider.chat([ChatMessage(role="user", content="hi")], [LOOKUP])

    config = calls[0]["config"]
    assert config.tools[0].function_declarations[0].name == "lookup_ticket"


def test_tool_round_trip_builds_gemini_messages():
    calls: list[dict] = []
    provider = make_provider(parts=[SimpleNamespace(text="done", function_call=None)], calls=calls)
    messages = [
        ChatMessage(role="user", content="question"),
        ChatMessage(
            role="assistant",
            tool_calls=[ToolCall(name="lookup_ticket", arguments={"ticket_id": 3})],
        ),
        ChatMessage(
            role="tool",
            content='{"id": 3}',
            tool_name="lookup_ticket",
        ),
    ]

    provider.chat(messages, [LOOKUP])

    contents = calls[0]["contents"]
    assert [c.role for c in contents] == ["user", "model", "user"]
    assert contents[1].parts[0].function_call.name == "lookup_ticket"
    assert contents[2].parts[0].function_response.name == "lookup_ticket"


def test_request_failure_is_wrapped_and_hides_api_key():
    provider = make_provider(error=RuntimeError("connection failed for key test-key"))

    with pytest.raises(AIProviderError) as info:
        provider.chat([ChatMessage(role="user", content="hi")], [])

    assert str(info.value) == "Gemini request failed"
    assert "test-key" not in str(info.value)


def test_a_wrong_key_is_explained_and_not_retried():
    details = {"error": {"code": 400, "message": "API key not valid.", "status": "INVALID_ARGUMENT"}}
    provider = make_provider(error=errors.ClientError(400, details))

    with pytest.raises(AIProviderError, match="Gemini rejected the API key") as info:
        provider.chat([ChatMessage(role="user", content="hi")], [])

    assert info.value.retryable is False
