import hashlib
import json
import logging
import math
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict, dataclass, field, fields

from app.core.exceptions import AIProviderError, VectorStoreError
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.vector_repository import VectorRepository
from app.services.cache import CacheBackend
from app.services.embeddings import Embedder
from app.services.text_processing import stem, tokenize

logger = logging.getLogger(__name__)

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

# Meaning finds reworded questions, words find exact names and codes. The weight was chosen with
# evaluation/compare_retrieval.py. The strengths are added, not the places in both lists (reciprocal rank
# fusion): by place, a passage with one ordinary word of the question could beat the one that answers it.
MEANING_WEIGHT = 0.8
# Without a close meaning, a passage counts as related only if it has enough of the question's key words:
# at least MIN_COVERAGE of them, and at least MIN_MATCHED_TERMS (or all of them, for short questions).
MIN_COVERAGE = 0.2
MIN_MATCHED_TERMS = 2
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
    vector_score: float = 0.0  # cosine similarity in ChromaDB. 0 when it is not among the closest passages
    fused_score: float = 0.0  # strength of both matches together (0 to 1)
    coverage: float = 0.0  # share of the question's key words found in this chunk
    matched_terms: int = 0  # how many of the question's key words were found
    rerank_score: float = 0.0  # fused_score, rounded for display (0 to 1)
    relevant: bool = False  # close enough in meaning, or enough shared key words, to be used as evidence


@dataclass
class RetrievalResult:
    query: str
    rewritten_query: str
    candidates: list[Candidate]
    cache_hit: bool
    filters: dict
    index_version: str
    key_terms: list[str] = field(default_factory=list)
    semantic: bool = False  # False when the search by meaning was not available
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
    if not documents:
        return []
    average_length = sum(len(doc) for doc in documents) / len(documents) or 1.0
    rarity = _rarity(query_terms, documents)

    scores: list[float] = []
    for doc in documents:
        term_counts = Counter(doc)
        length = BM25_K1 * (1 - BM25_B + BM25_B * len(doc) / average_length)
        scores.append(
            sum(
                weight * term_counts[term] * (BM25_K1 + 1) / (term_counts[term] + length)
                for term, weight in rarity.items()
                if term_counts[term]
            )
        )
    return scores


def _rarity(terms: list[str], documents: list[list[str]]) -> dict[str, float]:
    """How much each term tells (IDF): a word that few documents have counts for more."""
    words = [set(doc) for doc in documents]
    found = {term: sum(term in doc for doc in words) for term in set(terms)}
    return {term: math.log(1 + (len(words) - n + 0.5) / (n + 0.5)) for term, n in found.items()}


def keyword_strength(scores: list[float], key_terms: list[str], documents: list[list[str]]) -> list[float]:
    """BM25 scores as a share (0 to 1) of what a passage full of every key word would get.

    So one ordinary word out of a long question stays a weak match, even when no passage has a better one.
    """
    best_possible = sum(_rarity(key_terms, documents).values()) * (BM25_K1 + 1)
    return [min(1.0, score / best_possible) if best_possible else 0.0 for score in scores]


class HybridRetriever:
    """Finds passages by meaning (ChromaDB) and by words (BM25), and combines both.

    Pipeline:
      1. embed the question and ask ChromaDB for the passages closest in meaning
      2. rank the passages by keywords (BM25), with related words added to the question
      3. add up the strength of both matches, where meaning counts most
      4. put the usable passages first, drop repeated text and keep the top_k

    A passage only needs one of the two, so it is found even when it shares no word with the question.
    When Gemini or ChromaDB is not available, the search still works by keywords, and says so.
    """

    def __init__(
        self,
        repo: KnowledgeRepository,
        vectors: VectorRepository,
        embedder: Embedder,
        cache: CacheBackend,
        cache_ttl_seconds: int | None = 300,
        pool_size: int = 20,
    ):
        self.repo = repo
        self.vectors = vectors
        self.embedder = embedder
        self.cache = cache
        self.cache_ttl_seconds = cache_ttl_seconds
        self.pool_size = pool_size

    def search(
        self,
        query: str,
        top_k: int = 4,
        category: str | None = None,
        document_type: str | Sequence[str] | None = None,
        document_id: int | None = None,
        use_cache: bool = True,
    ) -> RetrievalResult:
        key_terms, expanded = rewrite_query(query)
        document_types = [document_type] if isinstance(document_type, str) else list(document_type or [])
        filters = {"category": category, "document_type": document_type, "document_id": document_id}
        version = self.repo.index_version()
        result = RetrievalResult(
            query=query,
            rewritten_query=" ".join(expanded),
            candidates=[],
            cache_hit=False,
            filters=filters,
            index_version=version,
            key_terms=key_terms,
        )

        cache_key = self._cache_key(query, filters, top_k, version)
        if use_cache:
            cached = self.cache.get(cache_key)
            if cached is not None:
                result.candidates = [Candidate(**item) for item in cached]
                result.cache_hit = result.semantic = True
                return result

        rows = self.repo.search_corpus(category, document_types, document_id)
        result.chunks_searched = len(rows)
        if not rows:
            return result
        similarity = self._similar(query, category, document_types, document_id)
        result.semantic = similarity is not None

        started = time.perf_counter()
        ranked = self._rank(rows, key_terms, expanded, similarity)
        result.reranked = len(ranked)
        result.candidates = ranked[:top_k]
        result.rerank_ms = round((time.perf_counter() - started) * 1000, 2)
        if result.semantic:  # a keyword-only result must not outlive the outage that caused it
            # Stored values are plain JSON and expire after the TTL.
            self.cache.set(cache_key, [asdict(c) for c in result.candidates], self.cache_ttl_seconds)
        return result

    def _similar(
        self, query: str, category: str | None, document_types: list[str], document_id: int | None
    ) -> dict[int, float] | None:
        """Cosine similarity of the closest chunks by chunk ID, or None when the search by meaning failed."""
        try:
            if not self.vectors.count():
                logger.warning("ChromaDB has no vectors. Run: python scripts/migrate_to_chroma.py")
                return None
            vector = self.embedder.embed_query(query)
            return self.vectors.search(vector, self.pool_size, category, document_types, document_id)
        except (AIProviderError, VectorStoreError) as exc:
            logger.warning("Search by meaning failed, so only keywords are used: %s", exc)
            return None

    def _rank(
        self,
        rows: list[tuple[KnowledgeChunk, KnowledgeDocument]],
        key_terms: list[str],
        expanded: list[str],
        similarity: dict[int, float] | None,
    ) -> list[Candidate]:
        """Every passage found by meaning or by words, best first."""
        token_lists = [tokenize(f"{document.title} {chunk.content}") for chunk, document in rows]
        keyword = bm25_scores(expanded, token_lists)
        meaning = [(similarity or {}).get(chunk.id, 0.0) for chunk, _ in rows]
        # ChromaDB always returns its closest passages, so the unrelated ones are left out here.
        related = [score if score >= self.embedder.min_similarity else 0.0 for score in meaning]

        by_word = keyword_strength(keyword, key_terms, token_lists)
        smallest = self.embedder.min_similarity
        by_meaning = [(score - smallest) / (1 - smallest) if score else 0.0 for score in related]
        weight = 0.0 if similarity is None else MEANING_WEIGHT

        needed_terms = min(MIN_MATCHED_TERMS, len(key_terms))
        candidates: list[Candidate] = []
        for i, (chunk, document) in enumerate(rows):
            if not (keyword[i] or related[i]):
                continue
            fused = weight * by_meaning[i] + (1 - weight) * by_word[i]
            matched = _matched(key_terms, token_lists[i])
            coverage = matched / len(key_terms) if key_terms else 0.0
            by_words = needed_terms > 0 and matched >= needed_terms and coverage >= MIN_COVERAGE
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
                    vector_score=round(meaning[i], 4),
                    fused_score=round(fused, 6),
                    coverage=round(coverage, 4),
                    matched_terms=matched,
                    rerank_score=round(fused, 4),
                    relevant=related[i] > 0 or by_words,
                )
            )
        # Usable passages first, so weak matches cannot push them out of the top_k.
        candidates.sort(key=lambda c: (not c.relevant, -c.fused_score))
        return _without_repeats(candidates)

    def _cache_key(self, query: str, filters: dict, top_k: int, version: str) -> str:
        raw = json.dumps(
            {
                # The whole question, not only its key words: two questions with the same words can differ in meaning.
                "query": " ".join(query.lower().split()),
                "filters": filters,
                "top_k": top_k,
                "index": version,
                "embedder": [self.embedder.name, self.embedder.dimensions, self.embedder.min_similarity],
                # Redis outlives a deployment: entries saved by code with other fields must not match.
                "fields": [f.name for f in fields(Candidate)],
            },
            sort_keys=True,
        )
        # Hash the key so the query text itself is not stored as a cache key.
        return "search:" + hashlib.sha256(raw.encode()).hexdigest()


def _without_repeats(candidates: list[Candidate]) -> list[Candidate]:
    """The same text can be in two documents. Only its best place is kept."""
    seen: set[str] = set()
    unique = []
    for candidate in candidates:
        text = " ".join(candidate.content.split())
        if text not in seen:
            seen.add(text)
            unique.append(candidate)
    return unique


def _matched(key_terms: list[str], chunk_terms: list[str]) -> int:
    present = set(chunk_terms)
    return sum(1 for term in key_terms if term in present)
