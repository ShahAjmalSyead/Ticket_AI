from fastapi import Depends, Request

from app.core.config import settings
from app.services.cache import CacheBackend, get_cache, get_redis
from app.services.embeddings import Embedder, LocalHashingEmbedder
from app.services.rate_limit import RateLimiter, RedisRateLimiter, SlidingWindowRateLimiter

_embedder: Embedder | None = None
_limiter: RateLimiter | None = None


def get_cache_dependency() -> CacheBackend:
    return get_cache()


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        _embedder = LocalHashingEmbedder()
    return _embedder


def get_rate_limiter() -> RateLimiter:
    global _limiter
    if _limiter is None:
        limit, connection = settings.rate_limit_per_minute, get_redis()
        _limiter = RedisRateLimiter(connection, limit) if connection else SlidingWindowRateLimiter(limit)
    return _limiter


def enforce_rate_limit(request: Request, limiter: RateLimiter = Depends(get_rate_limiter)) -> None:
    """Add to any route that calls an AI provider, so one client cannot run up the bill."""
    client = request.client.host if request.client else "unknown"
    limiter.check(client)
