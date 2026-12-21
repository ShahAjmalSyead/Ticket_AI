import json
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from threading import Lock
from typing import Any

logger = logging.getLogger(__name__)

# What may be cached: only data that is the same for everyone and can be rebuilt, which today
# means knowledge base search results. Never cache AI replies, ticket text or API keys.

KEY_PREFIX = "ai-support:"  # keeps this app's keys apart when Redis is shared
MAX_MEMORY_ITEMS = 1000
REDIS_TIMEOUT_SECONDS = 1
# After a Redis failure, do without it for this long, so an outage does not slow down every request.
REDIS_PAUSE_SECONDS = 30


class CacheBackend(ABC):
    """Stores JSON-friendly values for a limited time."""

    @abstractmethod
    def get(self, key: str) -> Any | None: ...

    @abstractmethod
    def set(self, key: str, value: Any, ttl_seconds: int | None) -> None:
        """Store a value. ttl_seconds=None means it does not expire by time."""


class MemoryCache(CacheBackend):
    """Cache inside this process. Used when no REDIS_URL is set, and in tests.

    When it is full, the oldest entry makes room for the new one.
    """

    def __init__(self, clock: Callable[[], float] = time.monotonic, max_items: int = MAX_MEMORY_ITEMS):
        self._clock = clock
        self._max_items = max_items
        self._items: dict[str, tuple[float | None, str]] = {}
        self._lock = Lock()  # requests run in several threads

    def get(self, key: str) -> Any | None:
        with self._lock:
            item = self._items.get(key)
            if item is None:
                return None
            expires_at, payload = item
            if expires_at is not None and self._clock() >= expires_at:
                del self._items[key]  # expired: remove it and report a miss
                return None
        return json.loads(payload)

    def set(self, key: str, value: Any, ttl_seconds: int | None) -> None:
        expires_at = None if ttl_seconds is None else self._clock() + ttl_seconds
        payload = json.dumps(value)
        with self._lock:
            self._items.pop(key, None)  # a rewritten entry counts as new
            while len(self._items) >= self._max_items:
                del self._items[next(iter(self._items))]
            self._items[key] = (expires_at, payload)


class RedisConnection:
    """A Redis client that never breaks a request: a failed command returns None."""

    def __init__(self, url: str, client: Any = None, clock: Callable[[], float] = time.monotonic):
        if client is None:
            import redis  # imported here so the app still runs without Redis installed

            client = redis.Redis.from_url(
                url, socket_timeout=REDIS_TIMEOUT_SECONDS, socket_connect_timeout=REDIS_TIMEOUT_SECONDS
            )
        self._client = client
        self._clock = clock
        self._paused_until = 0.0

    def run(self, command: Callable[[Any], Any]) -> Any | None:
        if self._clock() < self._paused_until:
            return None
        try:
            return command(self._client)
        except Exception as exc:
            # Only the error type: a connection error can repeat the URL, which can hold a password.
            logger.warning("Redis failed: %s. Trying again in %d s.", type(exc).__name__, REDIS_PAUSE_SECONDS)
            self._paused_until = self._clock() + REDIS_PAUSE_SECONDS
            return None


class RedisCache(CacheBackend):
    """Cache shared by every server process. Used when REDIS_URL is set."""

    def __init__(self, connection: RedisConnection):
        self._redis = connection

    def get(self, key: str) -> Any | None:
        payload = self._redis.run(lambda client: client.get(KEY_PREFIX + key))
        try:
            return None if payload is None else json.loads(payload)
        except ValueError:
            return None  # not written by this app: treat it as a miss

    def set(self, key: str, value: Any, ttl_seconds: int | None) -> None:
        payload = json.dumps(value)
        self._redis.run(lambda client: client.set(KEY_PREFIX + key, payload, ex=ttl_seconds))


_shared_redis: RedisConnection | None = None
_shared_cache: CacheBackend | None = None


def get_redis() -> RedisConnection | None:
    """The one Redis connection this process uses, or None when REDIS_URL is not set."""
    global _shared_redis
    from app.core.config import settings

    if _shared_redis is None and settings.redis_url:
        _shared_redis = RedisConnection(settings.redis_url)
    return _shared_redis


def get_cache() -> CacheBackend:
    """The one cache this process uses: Redis when it is set up, else this process's memory."""
    global _shared_cache
    if _shared_cache is None:
        connection = get_redis()
        _shared_cache = RedisCache(connection) if connection else MemoryCache()
    return _shared_cache
