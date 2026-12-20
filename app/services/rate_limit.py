import time
from collections import defaultdict, deque
from collections.abc import Callable

from app.core.exceptions import RateLimitExceededError


class SlidingWindowRateLimiter:
    """Allows at most `limit` calls per client in any `window_seconds` period.

    Kept in this process's memory. With several server processes, use a shared store.
    """

    def __init__(
        self,
        limit: int,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.limit = limit
        self.window_seconds = window_seconds
        self._clock = clock
        self._calls: dict[str, deque[float]] = defaultdict(deque)

    def check(self, client_id: str) -> None:
        """Record one call, or raise RateLimitExceededError if the client is over the limit."""
        now = self._clock()
        calls = self._calls[client_id]
        while calls and now - calls[0] >= self.window_seconds:
            calls.popleft()
        if len(calls) >= self.limit:
            retry_after = max(1, int(self.window_seconds - (now - calls[0])) + 1)
            raise RateLimitExceededError(retry_after)
        calls.append(now)
