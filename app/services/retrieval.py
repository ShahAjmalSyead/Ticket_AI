import hashlib
import json
import math
import time
from collections import Counter
from dataclasses import asdict, dataclass, field, fields

from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.repositories.knowledge_repository import KnowledgeRepository
from app.services.cache import CacheBackend
from app.services.embeddings import Embedder, cosine_similarity
from app.services.text_processing import stem, tokenize

# Rule-based query rewriting. A support word is expanded into the words customers and
# documents tend to use for the same thing. Keys are stemmed (see text_processing.stem).
QUERY_EXPANSIONS: dict[str, list[str]] = {
    "charg": ["payment", "billing", "duplicate"],
    "refund": ["money", "return", "cancel"],
    "cancel": ["refund", "order"],
    "login": ["sign", "password", "account"],
    "password": ["reset", "login"],
    "pay": ["payment"],
    "crash": ["error", "app"],
    "discount": ["code", "promo"],
    "invoic": ["bill", "billing"],
}

RRF_CONSTANT = 60  # standard constant for reciprocal rank fusion
BM25_K1 = 1.5
BM25_B = 0.75


@dataclass
class Candidate:
    chunk_id: int
    document_id: int
    title: str
    filename: str
    document_type: str
    category: str
    chunk_index: int
    content: str
    keyword_score: float = 0.0  # BM25 score
    vector_score: float = 0.0  # cosine similarity
    fused_score: float = 0.0  # reciprocal rank fusion of the two lists
    coverage: float = 0.0  # share of the question's key words found in this chunk
    matched_terms: int = 0  # how many of the question's key words were found
    rerank_score: float = 0.0
    details: dict = field(default_factory=dict)


@dataclass
class RetrievalResult:
    query: str
    rewritten_query: str
    candidates: list[Candidate]
    cache_hit: bool
    filters: dict
    index_version: str
    key_terms: list[str] = field(default_factory=list)
    # What the search did, for tracing. A cached result was neither searched nor reranked.
    chunks_searched: int = 0
    reranked: int = 0
    rerank_ms: float = 0.0


def rewrite_query(query: str) -> tuple[list[str], list[str]]:
    """Return (the question's key words, the key words plus their expansions)."""
    base = list(dict.fromkeys(tokenize(query)))  # unique, in order
    expanded = list(base)
    for word in base:
        for extra in QUERY_EXPANSIONS.get(word, []):
            extra = stem(extra)
            if extra not in expanded:
                expanded.append(extra)
    return base, expanded


def bm25_scores(query_terms: list[str], documents: list[list[str]]) -> list[float]:
    """Keyword relevance (Okapi BM25) of each document for the query terms."""
    count = len(documents)
    if count == 0:
        return []
    average_length = sum(len(doc) for doc in documents) / count or 1.0
    document_frequency: Counter[str] = Counter()
    for doc in documents:
        document_frequency.update(set(doc))

    scores: list[float] = []
    unique_terms = set(query_terms)
    for doc in documents:
        term_counts = Counter(doc)
        length = len(doc)
        score = 0.0
        for term in unique_terms:
            frequency = term_counts.get(term, 0)
            if not frequency:
                continue
            df = document_frequency[term]
            idf = math.log(1 + (count - df + 0.5) / (df + 0.5))
            norm = frequency + BM25_K1 * (1 - BM25_B + BM25_B * length / average_length)
            score += idf * frequency * (BM25_K1 + 1) / norm
        scores.append(score)
    return scores


def _ranks(scores: list[float]) -> dict[int, int]:
    """Map index -> rank (1 = best), counting only positive scores."""
    order = sorted((i for i, s in enumerate(scores) if s > 0), key=lambda i: -scores[i])
    return {index: rank for rank, index in enumerate(order, start=1)}


class HybridRetriever:
    """Keyword search + vector search, fused, reranked, and cached.

    Pipeline:
      1. rewrite the question (add related words)
      2. apply metadata filters (category, document type)
      3. keyword ranking (BM25) and vector ranking (cosine) over every chunk
      4. fuse both rankings with reciprocal rank fusion
      5. rerank the best candidates by how many of the question's key words they contain
      6. keep the top_k
    """

    def __init__(
        self,
        repo: KnowledgeRepository,
        embedder: Embedder,
        cache: CacheBackend,
        cache_ttl_seconds: int | None = 300,
        pool_size: int = 20,
    ):
        self.repo = repo
        self.embedder = embedder
        self.cache = cache
        self.cache_ttl_seconds = cache_ttl_seconds
        self.pool_size = pool_size

    def search(
        self,
        query: str,
        top_k: int = 4,
        category: str | None = None,
        document_type: str | None = None,
        use_cache: bool = True,
    ) -> RetrievalResult:
        key_terms, expanded = rewrite_query(query)
        filters = {"category": category, "document_type": document_type}
        version = self.repo.index_version()
        rewritten = " ".join(expanded)

        cache_key = self._cache_key(key_terms, filters, top_k, version)
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                return RetrievalResult(
                    query=query,
                    rewritten_query=rewritten,
                    candidates=[Candidate(**item) for item in cached],
                    cache_hit=True,
                    filters=filters,
                    index_version=version,
                    key_terms=key_terms,
                )

        candidates, stats = self._search_index(key_terms, expanded, top_k, category, document_type)
        # Cache only the ranked result. Stored values are plain JSON and expire after the TTL.
        self.cache.set(cache_key, [asdict(c) for c in candidates], self.cache_ttl_seconds)
        return RetrievalResult(
            query=query,
            rewritten_query=rewritten,
            candidates=candidates,
            cache_hit=False,
            filters=filters,
            index_version=version,
            key_terms=key_terms,
            **stats,
        )

    def _search_index(
        self,
        key_terms: list[str],
        expanded: list[str],
        top_k: int,
        category: str | None,
        document_type: str | None,
    ) -> tuple[list[Candidate], dict]:
        """The best candidates, and what the search did (see RetrievalResult)."""
        rows = self.repo.search_corpus(category, document_type)
        if not rows or not expanded:
            return [], {}
        stats = {"chunks_searched": len(rows)}

        chunks: list[KnowledgeChunk] = [row[0] for row in rows]
        documents: list[KnowledgeDocument] = [row[1] for row in rows]
        vectors: list[list[float] | None] = [row[2] for row in rows]
        token_lists = [tokenize(f"{doc.title} {chunk.content}") for chunk, doc in zip(chunks, documents)]

        keyword = bm25_scores(expanded, token_lists)
        query_vector = self.embedder.embed([" ".join(expanded)])[0]
        vector = [cosine_similarity(query_vector, v) if v else 0.0 for v in vectors]

        keyword_rank = _ranks(keyword)
        vector_rank = _ranks(vector)
        fused = [
            sum(
                1.0 / (RRF_CONSTANT + ranks[i])
                for ranks in (keyword_rank, vector_rank)
                if i in ranks
            )
            for i in range(len(rows))
        ]

        pool = sorted((i for i in range(len(rows)) if fused[i] > 0), key=lambda i: -fused[i])
        pool = pool[: self.pool_size]
        if not pool:
            return [], stats

        rerank_started = time.perf_counter()
        max_fused = max(fused[i] for i in pool)
        candidates: list[Candidate] = []
        for i in pool:
            chunk, document = chunks[i], documents[i]
            chunk_terms = token_lists[i]
            matched = _matched(key_terms, chunk_terms)
            coverage = matched / len(key_terms) if key_terms else 0.0
            phrase = _has_phrase(key_terms, chunk_terms)
            rerank = 0.7 * coverage + 0.2 * (fused[i] / max_fused) + 0.1 * phrase
            candidates.append(
                Candidate(
                    chunk_id=chunk.id,
                    document_id=document.id,
                    title=document.title,
                    filename=document.filename,
                    document_type=document.document_type,
                    category=document.category,
                    chunk_index=chunk.chunk_index,
                    content=chunk.content,
                    keyword_score=round(keyword[i], 4),
                    vector_score=round(vector[i], 4),
                    fused_score=round(fused[i], 6),
                    coverage=round(coverage, 4),
                    matched_terms=matched,
                    rerank_score=round(rerank, 4),
                )
            )

        candidates.sort(key=lambda c: -c.rerank_score)
        stats["reranked"] = len(candidates)
        stats["rerank_ms"] = round((time.perf_counter() - rerank_started) * 1000, 2)
        return candidates[:top_k], stats

    def _cache_key(self, key_terms: list[str], filters: dict, top_k: int, version: str) -> str:
        raw = json.dumps(
            {
                "terms": key_terms,
                "filters": filters,
                "top_k": top_k,
                "index": version,
                "embedder": self.embedder.name,
                # Redis outlives a deployment: entries saved by code with other fields must not match.
                "fields": [f.name for f in fields(Candidate)],
            },
            sort_keys=True,
        )
        # Hash the key so the query text itself is not stored as a cache key.
        return "search:" + hashlib.sha256(raw.encode()).hexdigest()


def _matched(key_terms: list[str], chunk_terms: list[str]) -> int:
    present = set(chunk_terms)
    return sum(1 for term in key_terms if term in present)


def _has_phrase(key_terms: list[str], chunk_terms: list[str]) -> int:
    """1 if two neighbouring question words appear next to each other in the chunk."""
    pairs = set(zip(chunk_terms, chunk_terms[1:]))
    return int(any(pair in pairs for pair in zip(key_terms, key_terms[1:])))
