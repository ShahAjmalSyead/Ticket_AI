import time
import uuid
from collections import deque
from collections.abc import Callable
from threading import Lock
from typing import Protocol

from app.core.exceptions import RateLimitExceededError
from app.services.cache import KEY_PREFIX, RedisConnection
from app.services.tracing import fingerprint

MAX_CLIENTS = 1000


class RateLimiter(Protocol):
    def check(self, client_id: str) -> None:
        """Record one call, or raise RateLimitExceededError if the client is over the limit."""


class SlidingWindowRateLimiter:
    """Allows at most `limit` calls per client in any `window_seconds` period.

    Kept in this process's memory. RedisRateLimiter shares the count between processes.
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
        self._calls: dict[str, deque[float]] = {}
        self._lock = Lock()  # requests run in several threads

    def check(self, client_id: str) -> None:
        """Record one call, or raise RateLimitExceededError if the client is over the limit."""
        now = self._clock()
        with self._lock:
            if len(self._calls) >= MAX_CLIENTS:  # forget clients with no recent call
                self._calls = {c: t for c, t in self._calls.items() if now - t[-1] < self.window_seconds}
            calls = self._calls.setdefault(client_id, deque())
            while calls and now - calls[0] >= self.window_seconds:
                calls.popleft()
            if len(calls) >= self.limit and calls:
                raise RateLimitExceededError(_retry_after(self.window_seconds - (now - calls[0])))
            calls.append(now)


class RedisRateLimiter:
    """The same limit, counted in Redis, so several server processes share it.

    While Redis is unavailable, each process counts for itself. Calls are never left unlimited.
    """

    def __init__(
        self,
        connection: RedisConnection,
        limit: int,
        window_seconds: float = 60.0,
        clock: Callable[[], float] = time.time,  # wall time, because processes compare it
    ):
        self.limit = limit
        self.window_seconds = window_seconds
        self._redis = connection
        self._clock = clock
        self._local = SlidingWindowRateLimiter(limit, window_seconds)

    def check(self, client_id: str) -> None:
        key = f"{KEY_PREFIX}rate:{fingerprint(client_id)}"  # the client's address is not stored
        now, call = self._clock(), uuid.uuid4().hex

        def record(client):
            # One transaction, so two requests at the same moment cannot both take the last place.
            pipeline = client.pipeline(transaction=True)
            pipeline.zremrangebyscore(key, 0, now - self.window_seconds)
            pipeline.zadd(key, {call: now})
            pipeline.zcard(key)
            pipeline.zrange(key, 0, 0, withscores=True)
            pipeline.expire(key, int(self.window_seconds) + 1)
            return pipeline.execute()

        result = self._redis.run(record)
        if result is None:
            self._local.check(client_id)
            return
        _, _, count, [(_, oldest)], _ = result
        if count > self.limit:
            self._redis.run(lambda client: client.zrem(key, call))  # a refused call does not count
            raise RateLimitExceededError(_retry_after(self.window_seconds - (now - oldest)))


def _retry_after(seconds: float) -> int:
    return max(1, int(seconds) + 1)
