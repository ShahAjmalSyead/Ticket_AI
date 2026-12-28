"""The log lines that every agent adds to the shared state."""

import time
from datetime import datetime, timezone

from app.core.redaction import redact


def log_event(agent: str, event: str, detail: str, started: float | None = None, **extra) -> dict:
    """One log line. started is the time.monotonic() at which the work began."""
    line = {
        "agent": agent,
        "event": event,
        "at": datetime.now(timezone.utc).isoformat(),
        "detail": redact(detail),
        **extra,
    }
    if started is not None:
        line["duration_ms"] = round((time.monotonic() - started) * 1000)
    return line
