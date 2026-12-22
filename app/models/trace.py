from datetime import datetime, timezone

from sqlalchemy import JSON, Boolean, DateTime, Float, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class LLMTrace(Base):
    """One recorded AI request: which model answered, how long it took, tokens, cost and steps.

    Prompts, API keys and customer text are NOT stored here. Each step only holds numbers,
    names and ids.
    """

    __tablename__ = "llm_traces"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    operation: Mapped[str] = mapped_column(String(50), index=True)
    ticket_id: Mapped[int | None] = mapped_column(Integer, nullable=True)
    status: Mapped[str] = mapped_column(String(30))
    provider: Mapped[str | None] = mapped_column(String(30), nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(50), nullable=True)
    latency_ms: Mapped[float] = mapped_column(Float)
    input_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    output_tokens: Mapped[int | None] = mapped_column(Integer, nullable=True)
    # Costs in USD at the prices of that moment, never recalculated. None when a price was unknown.
    # The first three are also None for requests recorded before they were added.
    usage_estimated: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    input_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    output_cost: Mapped[float | None] = mapped_column(Float, nullable=True)
    estimated_cost: Mapped[float | None] = mapped_column(Float, nullable=True)  # the total
    error_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    # Written by this app, never the provider's own text (see tracing.safe_message).
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Quality scores of the reply, for example {"faithfulness": 0.9}. None when there is no reply to score.
    scores: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    spans: Mapped[list] = mapped_column(JSON, default=list)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)


class EvaluationRun(Base):
    """One run of the RAG evaluation dataset, with its summary and per-case results."""

    __tablename__ = "evaluation_runs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    dataset: Mapped[str] = mapped_column(String(200))
    case_count: Mapped[int] = mapped_column(Integer)
    summary: Mapped[dict] = mapped_column(JSON)
    results: Mapped[list] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
