from collections import Counter, defaultdict

from app.models.trace import LLMTrace
from app.services.pricing import add


def _percentile(sorted_values: list[float], fraction: float) -> float | None:
    if not sorted_values:
        return None
    index = min(len(sorted_values) - 1, int(round(fraction * (len(sorted_values) - 1))))
    return sorted_values[index]


def _ai_calls(trace: LLMTrace) -> int:
    """Calls made to a provider for one request: tool rounds, retries and the fallback each count."""
    calls = 0
    for span in trace.spans or []:
        if span.get("name") == "generation":
            failed = len(span.get("failed_calls", []))
            # A step that failed made only failed calls. Without a retry list that was a single call.
            calls += max(failed, 1) if "error" in span else failed + 1
    return calls


def _has_tokens(value) -> bool:
    return value("input_tokens") is not None or value("output_tokens") is not None


def _usage(trace: LLMTrace) -> list[dict]:
    """The tokens and stored cost of every answered call, each with the model that answered it."""
    calls = [s for s in trace.spans or [] if s.get("name") == "generation" and _has_tokens(s.get)]
    if not calls and _has_tokens(lambda name: getattr(trace, name)):  # no details for each call
        calls = [
            {
                "input_tokens": trace.input_tokens,
                "output_tokens": trace.output_tokens,
                "input_cost": trace.input_cost,
                "output_cost": trace.output_cost,
                "estimated_cost": trace.estimated_cost,
            }
        ]
    return [{"provider": trace.provider, "model": trace.model, **call} for call in calls]


def _sum_usage(calls: list[dict]) -> dict:
    """Tokens and costs. A call without a price is counted in calls_without_price, never as free."""

    def total(name: str) -> float | None:
        known = [call[name] for call in calls if call.get(name) is not None]
        return add(*known) if known else None

    return {
        "input_tokens": sum(call.get("input_tokens") or 0 for call in calls),
        "output_tokens": sum(call.get("output_tokens") or 0 for call in calls),
        "input_cost": total("input_cost"),
        "output_cost": total("output_cost"),
        "estimated_cost": total("estimated_cost"),
        "calls_without_price": sum(call.get("estimated_cost") is None for call in calls),
        "calls_with_estimated_tokens": sum(call.get("usage") == "estimated" for call in calls),
    }


def _group(traces: list[LLMTrace], key) -> dict[tuple, dict]:
    """Requests, errors, time, tokens and costs per group. `key` picks the group from (provider, model).

    A request that used two models counts for both, but each call's tokens and cost only for its own.
    """
    requests: dict[tuple, list[LLMTrace]] = defaultdict(list)
    calls: dict[tuple, list[dict]] = defaultdict(list)
    for trace in traces:
        final = key(trace.provider, trace.model)
        groups = {final: None}
        for call in _usage(trace):
            group = key(call["provider"], call["model"])
            calls[group].append(call)
            groups[group] = None
        for group in groups:
            requests[group].append(trace)
    return {
        group: {
            "requests": len(used),
            "errors": sum(t.status == "error" and key(t.provider, t.model) == group for t in used),
            "average_latency_ms": round(sum(t.latency_ms for t in used) / len(used), 2),
            **_sum_usage(calls[group]),
        }
        for group, used in requests.items()
    }


def summarize_traces(traces: list[LLMTrace]) -> dict:
    """Totals and averages over recorded AI requests. Costs are the stored ones, not recalculated."""
    latencies = sorted(t.latency_ms for t in traces)
    errors = [t for t in traces if t.status == "error"]
    costed = [t for t in traces if t.estimated_cost is not None]

    retrievals = []
    for trace in traces:
        for span in trace.spans or []:
            if span.get("name") == "retrieval" and "cache_hit" in span:
                retrievals.append(bool(span["cache_hit"]))

    by_model = _group(traces, lambda provider, model: (provider or "unknown", model or "unknown"))
    by_provider = _group(traces, lambda provider, _: (provider or "unknown",))

    return {
        "requests": len(traces),
        "ai_calls": sum(_ai_calls(t) for t in traces),
        "errors": len(errors),
        "error_rate": round(len(errors) / len(traces), 4) if traces else 0.0,
        "average_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "p95_latency_ms": _percentile(latencies, 0.95),
        **_sum_usage([call for trace in traces for call in _usage(trace)]),
        "currency": "USD",
        "requests_with_cost_data": len(costed),
        "retrieval_cache_hit_rate": round(sum(retrievals) / len(retrievals), 4) if retrievals else None,
        "by_status": dict(Counter(t.status for t in traces)),
        "by_prompt_version": dict(Counter(t.prompt_version or "none" for t in traces)),
        "by_provider": {name: {"provider": name, **entry} for (name,), entry in by_provider.items()},
        "by_model": {
            f"{provider}/{model}": {"provider": provider, "model": model, **entry}
            for (provider, model), entry in by_model.items()
        },
    }
