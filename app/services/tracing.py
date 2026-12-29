import hashlib
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolSpec
from app.services.pricing import Pricing, add, calculate_cost, count_tokens


def fingerprint(text: str) -> str:
    """A short hash of text. Lets a trace show that two requests had the same input, without storing the text."""
    return hashlib.sha256(text.encode()).hexdigest()[:16]


def safe_message(exc: Exception) -> str | None:
    """The error text, only for errors whose text this app wrote itself (see integrations/errors.py).

    Any other error, such as a database error, can repeat customer data, so only its type is kept.
    """
    return str(exc) if isinstance(exc, AIProviderError) else None


class TracedProvider(AIProvider):
    """Records every call as an AI request of its own. For code that should not know about tracing."""

    def __init__(self, provider: AIProvider, traces, operation: str, ticket_id: int | None, pricing: Pricing):
        self.provider = provider
        self.name, self.model, self.label = provider.name, provider.model, provider.label
        self.traces = traces
        self.operation = operation
        self.ticket_id = ticket_id
        self.pricing = pricing

    @property
    def failures(self) -> list[dict[str, str]]:
        return getattr(self.provider, "failures", [])

    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> ProviderTurn:
        trace = Trace(operation=self.operation, ticket_id=self.ticket_id, pricing=self.pricing)
        try:
            return trace.chat(self.provider, messages, tools)
        except Exception as exc:
            trace.fail(exc)
            raise
        finally:
            self.traces.add_safely(trace.to_record())


@dataclass
class Trace:
    """Records the steps of one AI request: retrieval, reranking and generation.

    Each step is a span with its name, start, latency and details. The details hold numbers,
    names and ids only. Prompts, customer text and API keys are never stored.
    """

    operation: str
    ticket_id: int | None = None
    pricing: Pricing = field(default_factory=dict)
    spans: list[dict[str, Any]] = field(default_factory=list)
    status: str = "ok"
    error_type: str | None = None
    error_message: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    usage_estimated: bool = False  # True when a provider did not report its tokens
    input_cost: float | None = None
    output_cost: float | None = None
    estimated_cost: float | None = None  # input and output together
    scores: dict[str, Any] | None = None
    _unpriced: bool = False
    _started: float = field(default_factory=time.perf_counter)

    @contextmanager
    def span(self, name: str):
        """Time a step. Put details into the dict you are given. An exception marks the step as failed."""
        details: dict[str, Any] = {}
        # Add the step to the list when it starts, so the list keeps the order the steps really ran in.
        # Its timing is filled in when it ends.
        self.spans.append(details)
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
            details.update(name=name, started_ms=offset, latency_ms=latency)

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
            self._record_usage(details, *count_tokens(messages, tools, turn))
            return turn

    def _record_usage(self, details: dict[str, Any], input_tokens: int, output_tokens: int, estimated: bool) -> None:
        """Price one call at the rate of the model that answered it, and add it to the totals.

        The prices are stored with the call, so a later price change never alters its cost.
        """
        cost = calculate_cost(self.pricing, self.provider, self.model, input_tokens, output_tokens)
        details.update(
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            usage="estimated" if estimated else "reported",
            input_cost=cost and cost.input_cost,
            output_cost=cost and cost.output_cost,
            estimated_cost=cost and cost.total,
            input_per_million=cost and cost.input_per_million,
            output_per_million=cost and cost.output_per_million,
        )
        self.input_tokens = (self.input_tokens or 0) + input_tokens
        self.output_tokens = (self.output_tokens or 0) + output_tokens
        self.usage_estimated = self.usage_estimated or estimated
        # If the price of one call is unknown, so is the total of the request.
        self._unpriced = self._unpriced or cost is None
        if cost is None or self._unpriced:
            self.input_cost = self.output_cost = self.estimated_cost = None
            return
        self.input_cost = add(self.input_cost or 0, cost.input_cost)
        self.output_cost = add(self.output_cost or 0, cost.output_cost)
        self.estimated_cost = add(self.input_cost, self.output_cost)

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
                semantic=result.semantic,
                chunks_searched=result.chunks_searched,
                candidates=len(result.candidates),
                index_version=result.index_version,
                filters=result.filters,
            )
        # The retriever does both steps in one call, so the reranking time is moved to its own step.
        retrieval = details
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
            "usage_estimated": self.usage_estimated,
            "input_cost": self.input_cost,
            "output_cost": self.output_cost,
            "estimated_cost": self.estimated_cost,
            "error_type": self.error_type,
            "error_message": self.error_message,
            "scores": self.scores,
            "spans": sorted(self.spans, key=lambda span: span["started_ms"]),
        }
