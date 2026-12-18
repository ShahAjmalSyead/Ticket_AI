import json

import pytest

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ProviderTurn, ToolCall
from app.services.llm_service import MAX_TOOL_ROUNDS, TicketAIService, parse_analysis
from app.services.support_tools import LOOKUP_TICKET

VALID = {
    "category": "Technical",
    "priority": "Critical",
    "sentiment": "Negative",
    "summary": "The app crashes on login.",
    "requires_escalation": True,
    "suggested_response": "Thank you for reporting this.",
}


class ScriptedProvider(AIProvider):
    """Returns the given turns one by one. Records what it was sent."""

    name = "fake"
    model = "fake-model"

    def __init__(self, turns):
        self.turns = list(turns)
        self.seen_tools: list[list] = []

    def chat(self, messages, tools):
        self.seen_tools.append(list(tools))
        return self.turns.pop(0)


def text(data) -> ProviderTurn:
    return ProviderTurn(text=json.dumps(data) if isinstance(data, dict) else data)


def lookup(ticket_id=1) -> ProviderTurn:
    return ProviderTurn(
        text=None,
        tool_calls=[ToolCall(name="lookup_ticket", arguments={"ticket_id": ticket_id}, id="c1")],
    )


# ----- parsing -----

def test_valid_json_is_parsed():
    result = parse_analysis(json.dumps(VALID), "Gemini")
    assert result.category == "Technical"
    assert result.requires_escalation is True


def test_json_wrapped_in_code_block_is_accepted():
    wrapped = "```json\n" + json.dumps(VALID) + "\n```"
    assert parse_analysis(wrapped, "Gemini").priority == "Critical"


@pytest.mark.parametrize(
    "bad_text",
    [None, "", "Sorry, I cannot help.", json.dumps({**VALID, "category": "Shipping"}),
     json.dumps({k: v for k, v in VALID.items() if k != "summary"}), "[1, 2]"],
)
def test_malformed_or_incomplete_output_is_rejected(bad_text):
    with pytest.raises(AIProviderError, match="invalid response"):
        parse_analysis(bad_text, "Gemini")


def test_label_names_the_provider_in_the_error():
    with pytest.raises(AIProviderError, match="OpenAI returned an invalid response"):
        parse_analysis("nope", "OpenAI")


# ----- the tool loop -----

def test_plain_answer_needs_no_tools():
    provider = ScriptedProvider([text(VALID)])
    service = TicketAIService(provider)

    result = service.analyze("Subject", "Description")

    assert result.category == "Technical"
    assert len(provider.seen_tools) == 1


def test_tool_call_is_run_and_result_sent_back():
    calls = []

    def executor(name, arguments):
        calls.append((name, arguments))
        return {"id": 1, "subject": "Old issue"}

    provider = ScriptedProvider([lookup(1), text(VALID)])
    service = TicketAIService(provider, tools=[LOOKUP_TICKET], executor=executor)

    result = service.analyze("Subject", "See ticket 1")

    assert calls == [("lookup_ticket", {"ticket_id": 1})]
    assert result.priority == "Critical"


def test_unknown_tool_gives_error_to_ai_not_crash():
    provider = ScriptedProvider([
        ProviderTurn(text=None, tool_calls=[ToolCall(name="delete_everything", arguments={})]),
        text(VALID),
    ])
    service = TicketAIService(provider, tools=[LOOKUP_TICKET], executor=lambda n, a: {})

    assert service.analyze("S", "D").category == "Technical"


def test_failing_tool_gives_error_to_ai_not_crash():
    def broken(name, arguments):
        raise RuntimeError("database is down")

    provider = ScriptedProvider([lookup(1), text(VALID)])
    service = TicketAIService(provider, tools=[LOOKUP_TICKET], executor=broken)

    assert service.analyze("S", "D").category == "Technical"


def test_model_that_keeps_asking_for_tools_is_stopped():
    # More tool requests than allowed. The last round offers no tools,
    # so a tool request there is treated as an invalid response.
    provider = ScriptedProvider([lookup() for _ in range(MAX_TOOL_ROUNDS + 1)])
    service = TicketAIService(provider, tools=[LOOKUP_TICKET], executor=lambda n, a: {})

    with pytest.raises(AIProviderError, match="invalid response"):
        service.analyze("S", "D")


def test_last_round_offers_no_tools():
    provider = ScriptedProvider(
        [lookup() for _ in range(MAX_TOOL_ROUNDS)] + [text(VALID)]
    )
    service = TicketAIService(provider, tools=[LOOKUP_TICKET], executor=lambda n, a: {})

    service.analyze("S", "D")

    assert provider.seen_tools[-1] == []
