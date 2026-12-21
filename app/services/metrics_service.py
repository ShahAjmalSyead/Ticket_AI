from collections import Counter, defaultdict

from app.models.trace import LLMTrace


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


def summarize_traces(traces: list[LLMTrace]) -> dict:
    """Totals and averages over recorded AI requests. Costs are only summed where pricing is configured."""
    latencies = sorted(t.latency_ms for t in traces)
    errors = [t for t in traces if t.status == "error"]
    costed = [t for t in traces if t.estimated_cost is not None]

    retrievals = []
    for trace in traces:
        for span in trace.spans or []:
            if span.get("name") == "retrieval" and "cache_hit" in span:
                retrievals.append(bool(span["cache_hit"]))

    by_model: dict[str, dict] = defaultdict(
        lambda: {"requests": 0, "errors": 0, "average_latency_ms": 0.0, "input_tokens": 0, "output_tokens": 0, "estimated_cost": None}
    )
    for trace in traces:
        key = f"{trace.provider or 'unknown'}/{trace.model or 'unknown'}"
        entry = by_model[key]
        entry["requests"] += 1
        entry["errors"] += int(trace.status == "error")
        entry["average_latency_ms"] += trace.latency_ms  # the sum for now, divided below
        entry["input_tokens"] += trace.input_tokens or 0
        entry["output_tokens"] += trace.output_tokens or 0
        if trace.estimated_cost is not None:
            entry["estimated_cost"] = round((entry["estimated_cost"] or 0.0) + trace.estimated_cost, 8)

    for entry in by_model.values():
        entry["average_latency_ms"] = round(entry["average_latency_ms"] / entry["requests"], 2)

    return {
        "requests": len(traces),
        "ai_calls": sum(_ai_calls(t) for t in traces),
        "errors": len(errors),
        "error_rate": round(len(errors) / len(traces), 4) if traces else 0.0,
        "average_latency_ms": round(sum(latencies) / len(latencies), 2) if latencies else None,
        "p95_latency_ms": _percentile(latencies, 0.95),
        "input_tokens": sum(t.input_tokens or 0 for t in traces),
        "output_tokens": sum(t.output_tokens or 0 for t in traces),
        "estimated_cost": round(sum(t.estimated_cost for t in costed), 8) if costed else None,
        "requests_with_cost_data": len(costed),
        "retrieval_cache_hit_rate": round(sum(retrievals) / len(retrievals), 4) if retrievals else None,
        "by_status": dict(Counter(t.status for t in traces)),
        "by_prompt_version": dict(Counter(t.prompt_version or "none" for t in traces)),
        "by_model": dict(by_model),
    }
