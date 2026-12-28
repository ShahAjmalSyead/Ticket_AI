"""Run the RAG evaluation dataset and write the report.

Usage (from the project folder, after seeding the knowledge base):
    python -m evaluation.run_evaluation

Results are saved to the database and written to evaluation/reports/latest.json and latest.md.
This calls the configured AI provider once per case, and Gemini for the search.
Stop the app first: only one program may use ChromaDB at a time.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api.dependencies import get_embedder, get_retriever, get_vectors  # noqa: E402
from app.api.tickets import get_ai_provider  # noqa: E402
from app.core.chroma import chroma  # noqa: E402
from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.migrations import init_database  # noqa: E402
from app.models import knowledge as _knowledge_model  # noqa: E402,F401
from app.models import trace as _trace_model  # noqa: E402,F401
from app.repositories.knowledge_repository import KnowledgeRepository  # noqa: E402
from app.repositories.trace_repository import TraceRepository  # noqa: E402
from app.services.cache import get_cache  # noqa: E402
from app.services.evaluation_service import run_and_store, write_reports  # noqa: E402
from app.services.grounded_assist_service import GroundedAssistService  # noqa: E402
from app.services.pricing import load_pricing  # noqa: E402


def main() -> int:
    init_database(engine)
    db = SessionLocal()
    try:
        if not KnowledgeRepository(db).get_all():
            print("The knowledge base is empty. Run: python scripts/seed_knowledge.py")
            return 1

        provider = get_ai_provider(db)  # same provider the API uses (saved config, else .env)
        retriever = get_retriever(db, get_vectors(), get_embedder(), get_cache())
        assist = GroundedAssistService(
            retriever,
            provider,
            TraceRepository(db),
            top_k=settings.retrieval_top_k,
            pricing=load_pricing(db, settings.llm_pricing_json),
        )
        run = run_and_store(db, retriever, assist)
        json_path, md_path = write_reports(run)

        summary = run["summary"]
        print(f"Evaluation run {run['run_id']} on {run['dataset']} ({summary['cases']} cases)")
        print(f"  Precision@{summary['retrieval']['k']}: {summary['retrieval']['precision_at_k']}")
        print(f"  Recall@{summary['retrieval']['k']}:    {summary['retrieval']['recall_at_k']}")
        print(f"  Context relevance: {summary['retrieval']['context_relevance']}")
        print(f"  Failed (not scored): {summary['failed']}")
        print(f"  Faithfulness:      {summary['answers']['faithfulness']}")
        print(f"  Correctness (F1):  {summary['answers']['correctness']}")
        print(f"  Abstention accuracy: {summary['safety']['abstention_accuracy']}")
        print(f"  Unsupported answers: {summary['safety']['unsupported_answers']}")
        print(f"Report: {md_path}")
        print(f"JSON:   {json_path}")
        return 0
    finally:
        db.close()
        chroma.close()


if __name__ == "__main__":
    raise SystemExit(main())
