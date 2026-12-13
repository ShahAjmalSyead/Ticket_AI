from abc import ABC, abstractmethod
from typing import Literal

from pydantic import BaseModel, Field


class TicketAnalysis(BaseModel):
    """The shape every AI provider must return. Invalid values are rejected."""

    category: Literal["Technical", "Billing", "Account", "General"]
    priority: Literal["Low", "Medium", "High", "Critical"]
    sentiment: Literal["Positive", "Neutral", "Negative"]
    summary: str = Field(min_length=1)
    requires_escalation: bool
    suggested_response: str = Field(min_length=1)


class AIProvider(ABC):
    """Any AI service (Gemini today, another one later) implements this one method."""

    @abstractmethod
    def analyze_ticket(self, subject: str, description: str) -> TicketAnalysis:
        ...
