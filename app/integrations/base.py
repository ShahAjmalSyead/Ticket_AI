from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, Field


class TicketAnalysis(BaseModel):
    """The shape every AI provider must return. Invalid values are rejected."""

    category: Literal["Technical", "Billing", "Account", "General"]
    priority: Literal["Low", "Medium", "High", "Critical"]
    sentiment: Literal["Positive", "Neutral", "Negative"]
    summary: str = Field(min_length=1)
    requires_escalation: bool
    suggested_response: str = Field(min_length=1)


@dataclass
class ToolSpec:
    """A function the AI is allowed to call, described with a JSON schema."""

    name: str
    description: str
    parameters: dict[str, Any]


@dataclass
class ToolCall:
    """A request from the AI to run one of our tools."""

    name: str
    arguments: dict[str, Any]
    id: str | None = None


@dataclass
class ChatMessage:
    """One message in the conversation. Providers translate this into their own format."""

    role: Literal["user", "assistant", "tool"]
    content: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)  # assistant messages only
    tool_call_id: str | None = None  # tool messages only
    tool_name: str | None = None  # tool messages only
    # Some providers need their own raw reply sent back with tool results.
    provider_data: Any = None


@dataclass
class ProviderTurn:
    """What the AI answered in one call: text, tool requests, or both."""

    text: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)
    provider_data: Any = None
    # Token counts as reported by the provider. None when the provider does not say.
    input_tokens: int | None = None
    output_tokens: int | None = None


class AIProvider(ABC):
    """Any AI service (Gemini, OpenAI, ...) implements chat, and list_models to offer its models by name."""

    name: str
    model: str
    label: str | None = None  # the name shown in messages, when it differs from `name`

    @abstractmethod
    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> ProviderTurn:
        """Send the conversation and return one turn. Raises AIProviderError on failure."""
        ...

    def list_models(self) -> list[str]:
        """The ids of the models this key can use, newest first if known. Raises AIProviderError on failure."""
        raise NotImplementedError
