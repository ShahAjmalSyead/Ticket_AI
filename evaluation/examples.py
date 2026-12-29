"""Show what a good answer, weak retrieval and an unsupported answer look like to the evaluator.

Usage (from the project folder):
    python -m evaluation.examples

Search, checks and scoring are the real ones, run on the sample documents. Only the AI replies are
replayed, from evaluation/datasets/example_answers.json. It uses a temporary in-memory database,
calls no AI provider, and writes evaluation/reports/examples.md.
"""

import json
from pathlib import Path

from sqlalchemy import create_engine
from sqlalchemy.orm import Session

import app.main  # noqa: F401  (registers every database table)
from app.core.database import Base
from app.integrations.base import AIProvider, ProviderTurn
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.trace_repository import TraceRepository
from app.services.cache import MemoryCache
from app.services.evaluation_service import REPORTS_DIR, RAGEvaluator, load_dataset
from app.services.grounded_assist_service import GroundedAssistService
from app.services.knowledge_service import KnowledgeService
from app.services.retrieval import HybridRetriever
from app.services.sample_knowledge import KNOWLEDGE_BASE_DIR, SAMPLE_DOCUMENTS
from evaluation.offline import HashingEmbedder, temporary_vectors

EXAMPLES_FILE = Path(__file__).parent / "datasets" / "example_answers.json"


class ReplayProvider(AIProvider):
    """Returns one prepared reply that claims high confidence and cites the first source."""

    name = "replay"
    model = "prepared-reply"

    def __init__(self, example: dict):
        self.example = example

    def chat(self, messages, tools) -> ProviderTurn:
        supported = self.example["evidence_sufficient"]
        return ProviderTurn(
            text=json.dumps(
                {
                    "category": "General",
                    "priority": "Low",
                    "sentiment": "Neutral",
                    "summary": "Example",
                    "requires_escalation": False,
                    "suggested_response": self.example["reply"],
                    "cited_sources": [1] if supported else [],
                    "evidence_sufficient": supported,
                    "conflicting_information": False,
                    "confidence": "high",
                }
            )
        )


def run_examples() -> list[dict]:
    """Score every example. Each item has the example under `example` and the evaluator's `result`."""
    examples = json.loads(EXAMPLES_FILE.read_text(encoding="utf-8"))["examples"]
    cases = {case.id: case for case in load_dataset()[1]}
    engine = create_engine("sqlite://")
    embedder = HashingEmbedder()
    Base.metadata.create_all(engine)
    try:
        with Session(engine) as db, temporary_vectors(embedder) as vectors:
            cache = MemoryCache()
            knowledge = KnowledgeRepository(db)
            service = KnowledgeService(knowledge, vectors, embedder)
            for filename, (title, document_type, category) in SAMPLE_DOCUMENTS.items():
                data = (KNOWLEDGE_BASE_DIR / filename).read_bytes()
                service.upload(filename, data, title, document_type, category)
            retriever = HybridRetriever(knowledge, vectors, embedder, cache)

            scored = []
            for example in examples:
                assist = GroundedAssistService(retriever, ReplayProvider(example), TraceRepository(db))
                _, [result] = RAGEvaluator(retriever, assist).run([cases[example["case_id"]]])
                scored.append({"example": example, "result": result})
            return scored
    finally:
        engine.dispose()


def _score(value: float | None) -> str:
    return "not scored" if value is None else f"{value:.2f}"


def to_markdown(scored: list[dict]) -> str:
    lines = [
        "# Evaluation examples",
        "",
        "Made by `python -m evaluation.examples`. The replies are hand-written, not real model output.",
        "Search, checks and scores are the real ones, on the sample documents. The vectors are the offline",
        "ones, which compare words and not meaning, so that no AI is called.",
    ]
    for item in scored:
        example, result = item["example"], item["result"]
        lines += [
            "",
            f"## {example['title']} (`{result['label']}`)",
            "",
            f"- **Question:** {result['question']}",
            f"- **Expected source:** {', '.join(result['expected_sources'])}",
            f"- **Sources found:** {', '.join(result['retrieved_sources']) or 'none'}",
            f"- **Reply:** {example['reply'] if result['status'] != 'insufficient_evidence' else '(declined: no answer offered)'}",
            f"- **Precision@3:** {_score(result['precision_at_k'])}, **Recall@3:** {_score(result['recall_at_k'])}",
            f"- **Relevance:** {_score(result['relevance'])}, **Faithfulness:** {_score(result['faithfulness'])}, "
            f"**Correctness:** {_score(result['correctness'])}",
            "",
            example["why"],
        ]
    return "\n".join(lines) + "\n"


def main() -> int:
    scored = run_examples()
    path = REPORTS_DIR / "examples.md"
    path.write_text(to_markdown(scored), encoding="utf-8")
    for item in scored:
        print(f"{item['example']['title']}: labelled {item['result']['label']}")
    print(f"Report: {path}")
    return 0 if all(i["result"]["label"] == i["example"]["expected_label"] for i in scored) else 1


if __name__ == "__main__":
    raise SystemExit(main())
