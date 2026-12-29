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
from app.services.prompts import TICKET_ANALYSIS, get_prompt
from app.services.tracing import Trace

logger = logging.getLogger(__name__)

T = TypeVar("T", bound=BaseModel)

# How many times the AI may ask for a tool before we force a final answer.
MAX_TOOL_ROUNDS = 3

# Takes a tool name and its arguments, returns a JSON-friendly dict.
ToolExecutor = Callable[[str, dict], dict]


class TicketAIService:
    """Provider-neutral AI work: ticket analysis, and any conversation that uses tools.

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

    def analyze(self, subject: str, description: str, trace: Trace | None = None) -> TicketAnalysis:
        """Give a trace to record the prompt version and every AI and tool call."""
        trace = trace or Trace(operation="analyze")
        prompt = get_prompt(TICKET_ANALYSIS)
        trace.prompt_version = prompt.label
        messages = [
            ChatMessage(
                role="user",
                content=prompt.text.format(subject=subject, description=description),
            )
        ]
        return parse_analysis(self.converse(messages, trace), _label(self.provider))

    def converse(self, messages: list[ChatMessage], trace: Trace) -> str:
        """Let the AI use the tools until it answers. Returns its answer. Adds each step to messages."""
        for round_number in range(MAX_TOOL_ROUNDS + 1):
            # After the last allowed round, no tools are offered, so the AI must answer.
            tools = self.tools if round_number < MAX_TOOL_ROUNDS else []
            turn = trace.chat(self.provider, messages, tools)

            if not turn.tool_calls:
                if not turn.text or not turn.text.strip():
                    raise AIProviderError(f"{_label(self.provider)} returned an invalid response")
                return turn.text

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
                messages.append(self._run_tool(call, trace))

        raise AIProviderError(f"{_label(self.provider)} used too many tool calls")

    def _run_tool(self, call: ToolCall, trace: Trace) -> ChatMessage:
        """Run one tool. Problems become an error message for the AI, not a crash."""
        known = {tool.name for tool in self.tools}
        if self.executor is None or call.name not in known:
            result = {"error": f"Unknown tool: {call.name}"}
        else:
            try:
                with trace.span("tool") as details:
                    details["tool"] = call.name
                    result = self.executor(call.name, call.arguments)
            except Exception as exc:
                # The error text is left out: it can repeat the ticket or the tool's arguments.
                logger.error("Tool %s failed: %s", call.name, type(exc).__name__)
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


def _label(provider: AIProvider) -> str:
    return provider.label or provider.name
