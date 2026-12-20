import json
import logging
from collections.abc import Callable
from typing import TypeVar

from pydantic import BaseModel, ValidationError

from app.core.exceptions import AIProviderError
from app.integrations.base import (
    AIProvider,
    ChatMessage,
    TicketAnalysis,
    ToolCall,
    ToolSpec,
)

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# How many times the AI may ask for a tool before we force a final answer.
MAX_TOOL_ROUNDS = 3

PROMPT_TEMPLATE = """You are a customer support assistant.
Analyze the support ticket below and reply with ONLY a JSON object with these keys:
- category: one of Technical, Billing, Account, General
- priority: one of Low, Medium, High, Critical
- sentiment: one of Positive, Neutral, Negative
- summary: a short summary of the customer's issue
- requires_escalation: true or false
- suggested_response: a polite reply an agent can review before sending

If the ticket mentions another ticket number, you may use the lookup_ticket tool
to read that ticket before you answer. If the search_knowledge tool is available,
use it to check company policy or known fixes before writing suggested_response,
and do not promise anything the knowledge base does not support.

Subject: {subject}
Description: {description}
"""

# Takes a tool name and its arguments, returns a JSON-friendly dict.
ToolExecutor = Callable[[str, dict], dict]


class TicketAIService:
    """Provider-neutral ticket analysis: builds the prompt, runs tools, checks the answer.

    The providers only send and receive messages. All the rules live here.
    """

    def __init__(
        self,
        provider: AIProvider,
        tools: list[ToolSpec] | None = None,
        executor: ToolExecutor | None = None,
    ):
        self.provider = provider
        self.tools = tools or []
        self.executor = executor

    def analyze(self, subject: str, description: str) -> TicketAnalysis:
        messages = [
            ChatMessage(
                role="user",
                content=PROMPT_TEMPLATE.format(subject=subject, description=description),
            )
        ]

        for round_number in range(MAX_TOOL_ROUNDS + 1):
            # After the last allowed round, no tools are offered, so the AI must answer.
            tools = self.tools if round_number < MAX_TOOL_ROUNDS else []
            turn = self.provider.chat(messages, tools)

            if not turn.tool_calls:
                return parse_analysis(turn.text, _label(self.provider))

            if not tools:
                raise AIProviderError(f"{_label(self.provider)} returned an invalid response")

            messages.append(
                ChatMessage(
                    role="assistant",
                    content=turn.text or "",
                    tool_calls=turn.tool_calls,
                    provider_data=turn.provider_data,
                )
            )
            for call in turn.tool_calls:
                messages.append(self._run_tool(call))

        raise AIProviderError(f"{_label(self.provider)} used too many tool calls")

    def _run_tool(self, call: ToolCall) -> ChatMessage:
        """Run one tool. Problems become an error message for the AI, not a crash."""
        known = {tool.name for tool in self.tools}
        if self.executor is None or call.name not in known:
            result = {"error": f"Unknown tool: {call.name}"}
        else:
            try:
                result = self.executor(call.name, call.arguments)
            except Exception as exc:
                logger.error("Tool %s failed: %s: %s", call.name, type(exc).__name__, exc)
                result = {"error": f"Tool {call.name} failed"}

        return ChatMessage(
            role="tool",
            content=json.dumps(result),
            tool_call_id=call.id,
            tool_name=call.name,
        )


def parse_analysis(text: str | None, label: str = "AI") -> TicketAnalysis:
    """Turn the AI's text into a checked TicketAnalysis, or raise AIProviderError."""
    return parse_structured(text, TicketAnalysis, label)


def parse_structured(text: str | None, model: type[T], label: str = "AI") -> T:
    """Parse the AI's text as JSON and check it against a Pydantic model.

    Raises AIProviderError if the text is empty, is not JSON, or is missing or has
    invalid fields.
    """
    error_message = f"{label} returned an invalid response"
    if not text:
        raise AIProviderError(error_message)

    cleaned = text.strip()
    # Some models wrap JSON in a ```json ... ``` block. Remove that wrapper.
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`").strip()
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:].strip()

    try:
        data = json.loads(cleaned)
        return model.model_validate(data)
    except (json.JSONDecodeError, ValidationError, TypeError) as exc:
        raise AIProviderError(error_message) from exc


PROVIDER_LABELS = {"gemini": "Gemini", "openai": "OpenAI", "anthropic": "Anthropic"}


def _label(provider: AIProvider) -> str:
    return PROVIDER_LABELS.get(provider.name, provider.name)
