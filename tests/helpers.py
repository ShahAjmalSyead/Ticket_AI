import json

from app.integrations.base import AIProvider, ProviderTurn


class ScriptedProvider(AIProvider):
    """A fake provider that replays fixed replies. An Exception in the list is raised instead.

    The last item repeats if more calls are made. Every call's messages are kept in `calls`.
    """

    name = "scripted"
    model = "scripted-model"

    def __init__(self, replies, input_tokens: int | None = 200, output_tokens: int | None = 80):
        self.replies = list(replies)
        self.calls: list[list] = []
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens

    def chat(self, messages, tools) -> ProviderTurn:
        self.calls.append(messages)
        item = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(item, Exception):
            raise item
        return ProviderTurn(text=item, input_tokens=self.input_tokens, output_tokens=self.output_tokens)

    @property
    def prompt_text(self) -> str:
        return self.calls[-1][0].content


def draft_json(**overrides) -> str:
    """A valid grounded-answer reply. Override any field for a specific test."""
    data = {
        "category": "Billing",
        "priority": "High",
        "sentiment": "Negative",
        "summary": "Customer card payment was declined.",
        "requires_escalation": False,
        "suggested_response": "Please check your card details and contact your bank [S1].",
        "cited_sources": [1],
        "evidence_sufficient": True,
        "conflicting_information": False,
        "confidence": "high",
    }
    data.update(overrides)
    return json.dumps(data)
