import json
import logging
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from typing import Any

logger = logging.getLogger(__name__)

# The knowledge base "version" is stored in the cache. Every upload or delete changes it,
# so cached search results from before the change can never be returned.
INDEX_VERSION_KEY = "kb:index_version"


class CacheBackend(ABC):
    """Stores JSON-friendly values for a limited time."""

    @abstractmethod
    def get(self, key: str) -> Any | None: ...

    @abstractmethod
    def set(self, key: str, value: Any, ttl_seconds: int | None) -> None:
        """Store a value. ttl_seconds=None means it does not expire by time."""


class MemoryCache(CacheBackend):
    """Cache inside this process. Used when no REDIS_URL is set, and in tests."""

    def __init__(self, clock: Callable[[], float] = time.monotonic):
        self._clock = clock
        self._items: dict[str, tuple[float | None, str]] = {}

    def get(self, key: str) -> Any | None:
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
        self._items[key] = (expires_at, json.dumps(value))


class RedisCache(CacheBackend):
    """Cache shared by every server process. Used when REDIS_URL is set."""

    def __init__(self, url: str):
        import redis  # imported here so the app still runs without Redis installed

        self._client = redis.Redis.from_url(url, socket_timeout=2)

    def get(self, key: str) -> Any | None:
        try:
            payload = self._client.get(key)
        except Exception as exc:  # a cache failure must never break a request
            logger.warning("Redis read failed: %s", type(exc).__name__)
            return None
        return None if payload is None else json.loads(payload)

    def set(self, key: str, value: Any, ttl_seconds: int | None) -> None:
        try:
            self._client.set(key, json.dumps(value), ex=ttl_seconds)
        except Exception as exc:
            logger.warning("Redis write failed: %s", type(exc).__name__)


def build_cache(redis_url: str) -> CacheBackend:
    return RedisCache(redis_url) if redis_url else MemoryCache()


def get_index_version(cache: CacheBackend) -> str:
    return str(cache.get(INDEX_VERSION_KEY) or "0")


def bump_index_version(cache: CacheBackend) -> None:
    """Call after any change to the knowledge base. Old cache entries stop matching."""
    cache.set(INDEX_VERSION_KEY, str(time.time_ns()), ttl_seconds=None)


_shared_cache: CacheBackend | None = None


def get_cache() -> CacheBackend:
    """The one cache this process uses. Built from REDIS_URL the first time it is needed."""
    global _shared_cache
    if _shared_cache is None:
        from app.core.config import settings

        _shared_cache = build_cache(settings.redis_url)
    return _shared_cache
