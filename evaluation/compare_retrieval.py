"""Compare the search methods on the same questions and the same sample documents.

Usage (from the project folder):
    python -m evaluation.compare_retrieval

It uses real Gemini embeddings (a few small requests with GEMINI_API_KEY), a temporary ChromaDB folder and
an in-memory database, so the app's own data is not touched and the app may keep running.
Writes evaluation/reports/retrieval_comparison.md.
"""

import json
import time
from collections.abc import Callable
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.main  # noqa: F401  (registers every database table)
from app.api.dependencies import get_embedder
from app.core.database import Base
from app.core.exceptions import AIProviderError
from app.repositories.knowledge_repository import KnowledgeRepository
from app.services.cache import MemoryCache
from app.services.evaluation_service import REPORTS_DIR
from app.services.knowledge_service import KnowledgeService
from app.services.retrieval import HybridRetriever, bm25_scores, rewrite_query
from app.services.sample_knowledge import KNOWLEDGE_BASE_DIR, SAMPLE_DOCUMENTS
from app.services.text_processing import tokenize
from evaluation.offline import HashingEmbedder, temporary_vectors

DATASETS = Path(__file__).parent / "datasets"
RRF_CONSTANT = 60  # of the old search
TOP = 4  # how many passages the AI gets

# A method takes a question and gives (chunk ID, may be used as evidence), best first.
Method = Callable[[str], list[tuple[int, bool]]]


def old_search(rows) -> Method:
    """The search before Gemini and ChromaDB: BM25 and word-hashing vectors, reranked mostly by shared words."""
    embedder = HashingEmbedder()
    words = [tokenize(f"{document.title} {chunk.content}") for chunk, document in rows]
    vectors = embedder.embed_documents("", [chunk.content for chunk, _ in rows])

    def ranks(scores: list[float]) -> dict[int, int]:
        order = sorted((i for i, score in enumerate(scores) if score > 0), key=lambda i: -scores[i])
        return {i: place for place, i in enumerate(order, start=1)}

    def search(question: str) -> list[tuple[int, bool]]:
        key_terms, expanded = rewrite_query(question)
        query = embedder.embed_query(" ".join(expanded))
        both = [
            ranks(bm25_scores(expanded, words)),
            ranks([sum(a * b for a, b in zip(query, vector)) for vector in vectors]),
        ]
        fused = [sum(1 / (RRF_CONSTANT + r[i]) for r in both if i in r) for i in range(len(rows))]
        best = max(fused) or 1.0
        found = []
        for i, (chunk, _) in enumerate(rows):
            if not fused[i]:
                continue
            matched = sum(term in words[i] for term in key_terms)
            coverage = matched / len(key_terms) if key_terms else 0.0
            pairs = set(zip(words[i], words[i][1:]))
            phrase = any(pair in pairs for pair in zip(key_terms, key_terms[1:]))
            score = 0.7 * coverage + 0.2 * fused[i] / best + 0.1 * phrase
            found.append((score, chunk.id, coverage >= 0.2 and matched >= min(2, len(key_terms))))
        return [(chunk_id, usable) for _, chunk_id, usable in sorted(found, key=lambda item: -item[0])]

    return search


class CachedQuestions:
    """Embeds every question once, although several methods ask for it."""

    def __init__(self, embedder):
        self.embedder = embedder
        self.name, self.dimensions = embedder.name, embedder.dimensions
        self.min_similarity = embedder.min_similarity
        self.known: dict[str, list[float]] = {}

    def embed_documents(self, title: str, texts: list[str]) -> list[list[float]]:
        return self.embedder.embed_documents(title, texts)

    def embed_query(self, text: str) -> list[float]:
        if text not in self.known:
            self.known[text] = self.embedder.embed_query(text)
        return self.known[text]


class NoEmbedder(HashingEmbedder):
    """Stands for a Gemini outage: the search then uses BM25 alone."""

    def embed_query(self, text: str) -> list[float]:
        raise AIProviderError("Switched off to measure keywords alone", retryable=False)


def measure(method: Method, texts: dict[int, tuple[str, str]]) -> dict:
    """Score one method. `texts` has the file name and content of every chunk."""
    reworded = json.loads((DATASETS / "semantic_eval.json").read_text(encoding="utf-8"))["cases"]
    original = json.loads((DATASETS / "rag_eval.json").read_text(encoding="utf-8"))["cases"]
    places, usable, off_topic, recall, first, missed = [], 0, 0, [], 0, []
    for case in reworded:
        found = method(case["question"])[:TOP]
        if not case["expected_text"]:
            off_topic += any(ok for _, ok in found)
            continue
        place = next((n for n, (i, _) in enumerate(found, 1) if case["expected_text"] in texts[i][1]), None)
        places.append(place)
        usable += place is not None and found[place - 1][1]
        if place is None:
            missed.append(case["id"])
    for case in original:
        found = method(case["question"])[:TOP]
        expected = set(case["expected_sources"])
        if not expected:
            off_topic += any(ok for _, ok in found)
            continue
        files = [texts[i][0] for i, _ in found]
        recall.append(len(expected & set(files[:3])) / len(expected))
        first += files[:1] != [] and files[0] in expected
    return {
        "questions": len(places),
        "first": sum(place == 1 for place in places),
        "top": sum(place is not None for place in places),
        "usable": usable,
        "mrr": sum(1 / place for place in places if place) / len(places),
        "recall": sum(recall) / len(recall),
        "right_first": first,
        "with_source": len(recall),
        "off_topic": off_topic,
        "off_topic_questions": len(reworded) - len(places) + len(original) - len(recall),
        "missed": missed,
    }


def compare() -> dict[str, dict]:
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine)
    embedder = CachedQuestions(get_embedder())
    try:
        with Session(engine) as db, temporary_vectors(embedder) as vectors:
            repo = KnowledgeRepository(db)
            service = KnowledgeService(repo, vectors, embedder)
            for filename, (title, document_type, category) in SAMPLE_DOCUMENTS.items():
                service.upload(filename, (KNOWLEDGE_BASE_DIR / filename).read_bytes(), title, document_type, category)
            rows = repo.search_corpus()

            def through(chosen) -> Method:
                retriever = HybridRetriever(repo, vectors, chosen, MemoryCache())

                def search(question: str) -> list[tuple[int, bool]]:
                    result = retriever.search(question, top_k=TOP, use_cache=False)
                    if chosen is embedder and not result.semantic:
                        raise SystemExit("Gemini did not answer, so the comparison would be wrong. Try again later.")
                    return [(c.chunk_id, c.relevant) for c in result.candidates]

                return search

            def meaning_only(question: str) -> list[tuple[int, bool]]:
                found = vectors.search(embedder.embed_query(question), TOP)
                return [(chunk_id, score >= embedder.min_similarity) for chunk_id, score in found.items()]

            methods: dict[str, Method] = {
                "Old: BM25 + word hashing": old_search(rows),
                "BM25 alone": through(NoEmbedder()),
                "ChromaDB + Gemini alone": meaning_only,
                "New: BM25 + ChromaDB + Gemini": through(embedder),
            }
            texts = {chunk.id: (document.filename, chunk.content) for chunk, document in rows}
            return {name: measure(method, texts) for name, method in methods.items()}
    finally:
        engine.dispose()


def to_markdown(results: dict[str, dict], model: str) -> str:
    lines = [
        "# Search methods compared",
        "",
        f"Made by `python -m evaluation.compare_retrieval` on {time.strftime('%Y-%m-%d')} with `{model}`, on the sample",
        "documents. Reworded questions mean the same as a passage but use other words (`semantic_eval.json`).",
        "Original questions are the ones of the RAG evaluation (`rag_eval.json`).",
        "",
        f"| Method | Reworded: right passage first | Reworded: in the top {TOP} | Reworded: may be used as evidence "
        "| Mean reciprocal rank | Original: recall@3 | Original: right document first | Off-topic questions that got evidence |",
        "|---|---|---|---|---|---|---|---|",
    ]
    for name, r in results.items():
        lines.append(
            f"| {name} | {r['first']}/{r['questions']} | {r['top']}/{r['questions']} | {r['usable']}/{r['questions']} "
            f"| {r['mrr']:.2f} | {r['recall']:.2f} | {r['right_first']}/{r['with_source']} "
            f"| {r['off_topic']}/{r['off_topic_questions']} |"
        )
    lines += ["", f"Reworded questions without the right passage in the top {TOP}:", ""]
    lines += [f"- {name}: {', '.join(r['missed']) or 'none'}" for name, r in results.items()]
    return "\n".join(lines) + "\n"


def main() -> int:
    report = to_markdown(compare(), get_embedder().name)
    path = REPORTS_DIR / "retrieval_comparison.md"
    path.write_text(report, encoding="utf-8")
    print(report)
    print(f"Report: {path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
