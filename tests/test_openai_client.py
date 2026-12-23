import json

import httpx
import pytest

from app.core.exceptions import AIProviderError
from app.integrations.base import ChatMessage, ToolCall, ToolSpec
from app.integrations.openai_client import OpenAIProvider

LOOKUP = ToolSpec(
    name="lookup_ticket",
    description="Look up a ticket",
    parameters={"type": "object", "properties": {"ticket_id": {"type": "integer"}}},
)


def make_provider(handler) -> OpenAIProvider:
    """Uses a fake HTTP transport, so no real OpenAI call is made."""
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAIProvider(api_key="sk-test-secret", model="gpt-test", http_client=client)


def reply(message: dict):
    return httpx.Response(200, json={"choices": [{"message": message}]})


def test_text_reply_is_returned():
    provider = make_provider(lambda request: reply({"role": "assistant", "content": "hello"}))

    turn = provider.chat([ChatMessage(role="user", content="hi")], [])

    assert turn.text == "hello"
    assert turn.tool_calls == []


def test_tool_call_arguments_are_parsed():
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call_1",
                "type": "function",
                "function": {"name": "lookup_ticket", "arguments": '{"ticket_id": 5}'},
            }
        ],
    }
    provider = make_provider(lambda request: reply(message))

    turn = provider.chat([ChatMessage(role="user", content="hi")], [LOOKUP])

    assert turn.tool_calls == [
        ToolCall(name="lookup_ticket", arguments={"ticket_id": 5}, id="call_1")
    ]


def test_request_sends_model_tools_and_auth_header():
    seen = {}

    def handler(request: httpx.Request):
        seen["body"] = json.loads(request.content)
        seen["auth"] = request.headers["Authorization"]
        return reply({"role": "assistant", "content": "ok"})

    provider = make_provider(handler)
    provider.chat([ChatMessage(role="user", content="hi")], [LOOKUP])

    assert seen["body"]["model"] == "gpt-test"
    assert seen["body"]["tools"][0]["function"]["name"] == "lookup_ticket"
    assert seen["auth"] == "Bearer sk-test-secret"


def test_bad_tool_arguments_are_rejected():
    message = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {"id": "c", "type": "function", "function": {"name": "lookup_ticket", "arguments": "{oops"}}
        ],
    }
    provider = make_provider(lambda request: reply(message))

    with pytest.raises(AIProviderError, match="invalid response"):
        provider.chat([ChatMessage(role="user", content="hi")], [LOOKUP])


def test_http_error_is_wrapped_and_hides_api_key():
    provider = make_provider(lambda request: httpx.Response(500, json={"error": "down"}))

    with pytest.raises(AIProviderError) as info:
        provider.chat([ChatMessage(role="user", content="hi")], [])

    assert str(info.value) == "OpenAI request failed"
    assert "sk-test-secret" not in str(info.value)
