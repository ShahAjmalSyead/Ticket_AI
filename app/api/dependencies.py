from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.core.chroma import chroma
from app.core.config import settings
from app.core.database import get_db
from app.integrations.gemini_embedder import GeminiEmbedder
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.vector_repository import VectorRepository
from app.services.cache import CacheBackend, get_cache, get_redis
from app.services.embeddings import Embedder
from app.services.rate_limit import RateLimiter, RedisRateLimiter, SlidingWindowRateLimiter
from app.services.retrieval import HybridRetriever

_embedder: Embedder | None = None
_vectors: VectorRepository | None = None
_limiter: RateLimiter | None = None


def get_cache_dependency() -> CacheBackend:
    return get_cache()


def get_embedder() -> Embedder:
    global _embedder
    if _embedder is None:
        _embedder = GeminiEmbedder(
            settings.gemini_api_key,
            settings.embedding_model,
            settings.embedding_dimensions,
            settings.embedding_min_similarity,
            timeout_seconds=settings.llm_timeout_seconds,
            max_retries=settings.llm_max_retries,
            backoff_seconds=settings.llm_retry_backoff_seconds,
            retry_budget_seconds=settings.llm_retry_budget_seconds,
        )
    return _embedder


def get_vectors() -> VectorRepository:
    """Opens nothing yet: a problem with ChromaDB shows when it is used, and searches then use keywords."""
    global _vectors
    if _vectors is None:
        _vectors = VectorRepository(chroma, settings.embedding_model, settings.embedding_dimensions)
    return _vectors


def get_retriever(
    db: Session = Depends(get_db),
    vectors: VectorRepository = Depends(get_vectors),
    embedder: Embedder = Depends(get_embedder),
    cache: CacheBackend = Depends(get_cache_dependency),
) -> HybridRetriever:
    return HybridRetriever(
        KnowledgeRepository(db), vectors, embedder, cache, cache_ttl_seconds=settings.cache_ttl_seconds
    )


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
