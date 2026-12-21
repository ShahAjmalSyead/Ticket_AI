"""Anthropic provider tests. The SDK client is replaced by a fake: no network calls."""

import json
from types import SimpleNamespace

import anthropic
import httpx2
import pytest

from app.core.exceptions import AIProviderError
from app.integrations.anthropic_client import FALLBACK_BETA, AnthropicProvider
from app.integrations.base import ChatMessage, ToolCall, ToolSpec
from app.services.llm_service import TicketAIService

VALID = {
    "category": "Billing",
    "priority": "High",
    "sentiment": "Negative",
    "summary": "Customer was charged twice.",
    "requires_escalation": False,
    "suggested_response": "Sorry about the double charge.",
}

TOOL = ToolSpec(
    name="lookup_ticket",
    description="Look up a ticket",
    parameters={"type": "object", "properties": {"ticket_id": {"type": "integer"}}, "required": ["ticket_id"]},
)


def block(type_, **fields):
    return SimpleNamespace(type=type_, **fields)


def response(content, stop_reason="end_turn", input_tokens=10, output_tokens=5):
    return SimpleNamespace(
        content=content,
        stop_reason=stop_reason,
        usage=SimpleNamespace(input_tokens=input_tokens, output_tokens=output_tokens),
    )


class FakeClient:
    """Stands in for anthropic.Anthropic. Replays responses and records requests."""

    def __init__(self, replies):
        self.replies = list(replies)
        self.requests: list[dict] = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(create=self._create))

    def _create(self, **request):
        self.requests.append(request)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply


def provider(replies):
    client = FakeClient(replies)
    return AnthropicProvider("test-key", "claude-test", client=client), client


def test_text_reply_and_token_counts():
    p, client = provider([response([block("thinking", thinking=""), block("text", text="hello")])])

    turn = p.chat([ChatMessage(role="user", content="hi")], [])

    assert turn.text == "hello"
    assert turn.tool_calls == []
    assert (turn.input_tokens, turn.output_tokens) == (10, 5)
    request = client.requests[0]
    assert request["model"] == "claude-test"
    assert request["messages"] == [{"role": "user", "content": "hi"}]
    assert "tools" not in request
    # Server-side fallback is on, so a policy decline is retried on another model.
    assert request["betas"] == [FALLBACK_BETA]
    assert request["fallbacks"] == "default"


def test_tools_are_sent_as_input_schema():
    p, client = provider([response([block("text", text="ok")])])

    p.chat([ChatMessage(role="user", content="hi")], [TOOL])

    assert client.requests[0]["tools"] == [
        {"name": "lookup_ticket", "description": "Look up a ticket", "input_schema": TOOL.parameters}
    ]


def test_tool_use_block_becomes_tool_call():
    content = [block("tool_use", id="tu_1", name="lookup_ticket", input={"ticket_id": 7})]
    p, _ = provider([response(content, stop_reason="tool_use")])

    turn = p.chat([ChatMessage(role="user", content="hi")], [TOOL])

    assert turn.tool_calls == [ToolCall(name="lookup_ticket", arguments={"ticket_id": 7}, id="tu_1")]
    assert turn.provider_data is content


def test_tool_results_are_grouped_in_one_user_message_and_reply_replayed():
    raw = [block("thinking", thinking=""), block("tool_use", id="a", name="lookup_ticket", input={})]
    messages = [
        ChatMessage(role="user", content="hi"),
        ChatMessage(role="assistant", tool_calls=[ToolCall("lookup_ticket", {}, "a")], provider_data=raw),
        ChatMessage(role="tool", content='{"x": 1}', tool_call_id="a", tool_name="lookup_ticket"),
        ChatMessage(role="tool", content='{"y": 2}', tool_call_id="b", tool_name="lookup_ticket"),
    ]
    p, client = provider([response([block("text", text="done")])])

    p.chat(messages, [TOOL])

    sent = client.requests[0]["messages"]
    assert len(sent) == 3
    # Claude's own reply (thinking included) goes back unchanged.
    assert sent[1] == {"role": "assistant", "content": raw}
    assert sent[2] == {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": "a", "content": '{"x": 1}'},
            {"type": "tool_result", "tool_use_id": "b", "content": '{"y": 2}'},
        ],
    }


def test_assistant_message_without_raw_reply_is_rebuilt():
    messages = [
        ChatMessage(role="user", content="hi"),
        ChatMessage(role="assistant", content="checking", tool_calls=[ToolCall("lookup_ticket", {"ticket_id": 1}, "a")]),
    ]
    p, client = provider([response([block("text", text="ok")])])

    p.chat(messages, [])

    assert client.requests[0]["messages"][1]["content"] == [
        {"type": "text", "text": "checking"},
        {"type": "tool_use", "id": "a", "name": "lookup_ticket", "input": {"ticket_id": 1}},
    ]


def test_refusal_is_an_error():
    p, _ = provider([response([], stop_reason="refusal")])

    with pytest.raises(AIProviderError, match="declined"):
        p.chat([ChatMessage(role="user", content="hi")], [])


def test_api_error_becomes_provider_error():
    request = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")
    p, _ = provider([anthropic.APIConnectionError(request=request)])

    with pytest.raises(AIProviderError, match="Could not connect to Anthropic"):
        p.chat([ChatMessage(role="user", content="hi")], [])


def test_malformed_response_is_an_error():
    p, _ = provider([SimpleNamespace(stop_reason="end_turn")])  # no content

    with pytest.raises(AIProviderError, match="invalid response"):
        p.chat([ChatMessage(role="user", content="hi")], [])


def test_full_tool_calling_workflow_with_the_ai_service():
    """Claude asks for a tool, gets the result, then answers with valid JSON."""
    first = [block("tool_use", id="tu_1", name="lookup_ticket", input={"ticket_id": 1})]
    p, client = provider([
        response(first, stop_reason="tool_use"),
        response([block("text", text=json.dumps(VALID))]),
    ])
    calls = []

    def executor(name, arguments):
        calls.append((name, arguments))
        return {"id": 1, "subject": "Double charge"}

    result = TicketAIService(p, tools=[TOOL], executor=executor).analyze("Charged twice", "See ticket 1")

    assert result.category == "Billing"
    assert calls == [("lookup_ticket", {"ticket_id": 1})]
    second_messages = client.requests[1]["messages"]
    assert second_messages[-1]["content"][0]["tool_use_id"] == "tu_1"


def test_invalid_json_from_claude_is_rejected():
    p, _ = provider([response([block("text", text="not json")])])

    with pytest.raises(AIProviderError, match="Anthropic returned an invalid response"):
        TicketAIService(p).analyze("s", "d")


def test_another_service_gets_the_standard_request_at_its_own_address():
    p = AnthropicProvider("key", "other-model", base_url="https://other.example/v1")
    requests = []
    reply = response([block("text", text="hi")])
    assert str(p.client.base_url).rstrip("/") == "https://other.example"
    p.client = SimpleNamespace(messages=SimpleNamespace(create=lambda **r: requests.append(r) or reply))

    assert p.chat([ChatMessage(role="user", content="hi")], []).text == "hi"
    assert "betas" not in requests[0] and "fallbacks" not in requests[0]
