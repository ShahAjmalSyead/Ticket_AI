import hashlib
import json
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolSpec

logger = logging.getLogger(__name__)


def parse_pricing(raw: str) -> dict[str, dict[str, float]]:
    """Read LLM_PRICING_JSON. Returns {} if it is empty or invalid, so tracing never blocks a request."""
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except json.JSONDecodeError:
        logger.warning("LLM_PRICING_JSON is not valid JSON. Cost tracking is turned off.")
        return {}
    if not isinstance(data, dict):
        logger.warning("LLM_PRICING_JSON must be a JSON object. Cost tracking is turned off.")
        return {}
    return data


def estimate_cost(
    pricing: dict[str, dict[str, float]],
    model: str | None,
    input_tokens: int | None,
    output_tokens: int | None,
) -> float | None:
    """Estimated USD cost, or None when the model's prices or the token counts are unknown."""
    if model is None or model not in pricing or input_tokens is None or output_tokens is None:
        return None
    price = pricing[model]
    try:
        return round(
            input_tokens / 1_000_000 * float(price["input_per_million"])
            + output_tokens / 1_000_000 * float(price["output_per_million"]),
            8,
        )
    except (KeyError, TypeError, ValueError):
        return None


def fingerprint(text: str) -> str:
    """A short hash of text. Lets a trace show that two requests had the same input, without storing the text."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def safe_message(exc: Exception) -> str | None:
    """The error text, only for errors whose text this app wrote itself (see integrations/errors.py).

    Any other error, such as a database error, can repeat customer data, so only its type is kept.
    """
    return str(exc) if isinstance(exc, AIProviderError) else None


@dataclass
class Trace:
    """Records the steps of one AI request: retrieval, reranking and generation.

    Each step is a span with its name, start, latency and details. The details hold numbers,
    names and ids only. Prompts, customer text and API keys are never stored.
    """

    operation: str
    ticket_id: int | None = None
    pricing: dict[str, dict[str, float]] = field(default_factory=dict)
    spans: list[dict[str, Any]] = field(default_factory=list)
    status: str = "ok"
    error_type: str | None = None
    error_message: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost: float | None = None
    scores: dict[str, Any] | None = None
    _costs: list[float | None] = field(default_factory=list)
    _started: float = field(default_factory=time.perf_counter)

    @contextmanager
    def span(self, name: str):
        """Time a step. Put details into the dict you are given. An exception marks the step as failed."""
        details: dict[str, Any] = {}
        started = time.perf_counter()
        try:
            yield details
        except Exception as exc:
            details["error"] = type(exc).__name__
            details["error_message"] = safe_message(exc)
            raise
        finally:
            latency = round((time.perf_counter() - started) * 1000, 2)
            offset = round((started - self._started) * 1000, 2)
            self.spans.append({"name": name, "started_ms": offset, "latency_ms": latency, **details})

    def chat(self, provider: AIProvider, messages: list[ChatMessage], tools: list[ToolSpec]) -> ProviderTurn:
        """Call the AI and record who answered, tokens, cost, and any failed tries before the answer."""
        with self.span("generation") as details:
            self.provider, self.model = provider.name, provider.model
            try:
                turn = provider.chat(messages, tools)
                # With a fallback, the provider that answered can differ from the one that was asked.
                self.provider, self.model = getattr(provider, "served_by", None) or (self.provider, self.model)
            except AIProviderError:
                if failures := getattr(provider, "failures", None):
                    self.provider, self.model = failures[-1]["provider"], failures[-1]["model"]
                raise
            finally:
                details.update(provider=self.provider, model=self.model)
                if failures := getattr(provider, "failures", None):
                    details["failed_calls"] = list(failures)
            cost = estimate_cost(self.pricing, self.model, turn.input_tokens, turn.output_tokens)
            details.update(input_tokens=turn.input_tokens, output_tokens=turn.output_tokens, estimated_cost=cost)
            self.add_tokens(turn.input_tokens, turn.output_tokens)
            # Each call is priced at its own model's rate. If one price is unknown, so is the total.
            self._costs.append(cost)
            self.estimated_cost = None if None in self._costs else round(sum(self._costs), 8)
            return turn

    def search(self, retriever, query: str, **options):
        """Search the knowledge base and record retrieval and reranking as two steps.

        Returns the result and the recorded passages, so the caller can add what became of each one.
        """
        with self.span("retrieval") as details:
            result = retriever.search(query, **options)
            details.update(
                query_fingerprint=fingerprint(query),
                rewritten_query_terms=len(result.rewritten_query.split()),
                cache_hit=result.cache_hit,
                chunks_searched=result.chunks_searched,
                candidates=len(result.candidates),
                index_version=result.index_version,
                filters=result.filters,
            )
        # The retriever does both steps in one call, so the reranking time is moved to its own step.
        retrieval = self.spans[-1]
        retrieval["latency_ms"] = round(max(0.0, retrieval["latency_ms"] - result.rerank_ms), 2)
        passages = [
            {
                "chunk_id": c.chunk_id,
                "document_id": c.document_id,
                "filename": c.filename,
                "keyword_score": c.keyword_score,
                "vector_score": c.vector_score,
                "coverage": c.coverage,
                "rerank_score": c.rerank_score,
            }
            for c in result.candidates
        ]
        self.spans.append(
            {
                "name": "rerank",
                "started_ms": round(retrieval["started_ms"] + retrieval["latency_ms"], 2),
                "latency_ms": result.rerank_ms,
                "reranked": result.reranked,
                "passages": passages,
            }
        )
        return result, passages

    def fail(self, exc: Exception) -> None:
        self.status = "error"
        self.error_type = type(exc).__name__
        self.error_message = safe_message(exc)

    def add_tokens(self, input_tokens: int | None, output_tokens: int | None) -> None:
        """Add up tokens across calls (one request can make more than one call)."""
        if input_tokens is not None:
            self.input_tokens = (self.input_tokens or 0) + input_tokens
        if output_tokens is not None:
            self.output_tokens = (self.output_tokens or 0) + output_tokens

    def total_latency_ms(self) -> float:
        return round((time.perf_counter() - self._started) * 1000, 2)

    def to_record(self) -> dict[str, Any]:
        return {
            "operation": self.operation,
            "ticket_id": self.ticket_id,
            "status": self.status,
            "provider": self.provider,
            "model": self.model,
            "prompt_version": self.prompt_version,
            "latency_ms": self.total_latency_ms(),
            "input_tokens": self.input_tokens,
            "output_tokens": self.output_tokens,
            "estimated_cost": self.estimated_cost,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "scores": self.scores,
            "spans": sorted(self.spans, key=lambda span: span["started_ms"]),
        }
