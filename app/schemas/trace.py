from datetime import datetime

from pydantic import BaseModel, ConfigDict


class TraceSummary(BaseModel):
    """One AI request in the list. Holds no prompt, ticket text or key."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    operation: str  # analyze, assist, chat, workflow, evaluation or connection_test
    ticket_id: int | None
    status: str
    provider: str | None
    model: str | None
    prompt_version: str | None
    latency_ms: float
    input_tokens: int | None
    output_tokens: int | None
    usage_estimated: bool | None
    input_cost: float | None
    output_cost: float | None
    estimated_cost: float | None  # input and output together, in USD
    error_type: str | None
    error_message: str | None
    created_at: datetime


class TraceDetail(TraceSummary):
    """One AI request with its quality scores and every step in order."""

    scores: dict | None
    spans: list[dict]


class PromptVersion(BaseModel):
    """One version of a prompt, with {placeholders} where the ticket and sources go."""

    label: str  # as recorded in traces and replies, for example "grounded_support@v1"
    name: str
    version: str
    is_active: bool
    text: str
