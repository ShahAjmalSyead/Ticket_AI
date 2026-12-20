import hashlib
import json
import logging
import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from typing import Any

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


@dataclass
class Trace:
    """Records the steps of one AI request: retrieval, reranking and generation.

    Each step is a span with its name, latency and details. The details hold numbers,
    names and ids only. Prompts, customer text and API keys are never stored.
    """

    operation: str
    ticket_id: int | None = None
    spans: list[dict[str, Any]] = field(default_factory=list)
    status: str = "ok"
    error_type: str | None = None
    provider: str | None = None
    model: str | None = None
    prompt_version: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    estimated_cost: float | None = None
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
            raise
        finally:
            latency = round((time.perf_counter() - started) * 1000, 2)
            self.spans.append({"name": name, "latency_ms": latency, **details})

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
            "spans": self.spans,
        }
