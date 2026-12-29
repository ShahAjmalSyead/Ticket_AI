"""Load the sample knowledge documents into the database (safe to run more than once).

Usage (from the project folder):
    python scripts/seed_knowledge.py

Stop the app first: only one program may use ChromaDB at a time. It embeds the text with GEMINI_API_KEY.
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.api.dependencies import get_embedder, get_vectors  # noqa: E402
from app.core.chroma import chroma  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.exceptions import AIProviderError, VectorStoreError  # noqa: E402
from app.core.migrations import init_database  # noqa: E402
from app.models import knowledge as _knowledge_model  # noqa: E402,F401
from app.models import trace as _trace_model  # noqa: E402,F401
from app.repositories.knowledge_repository import KnowledgeRepository  # noqa: E402
from app.services.knowledge_service import KnowledgeService  # noqa: E402
from app.services.sample_knowledge import KNOWLEDGE_BASE_DIR, SAMPLE_DOCUMENTS  # noqa: E402


def main() -> int:
    init_database(engine)
    db = SessionLocal()
    try:
        repo = KnowledgeRepository(db)
        service = KnowledgeService(repo, get_vectors(), get_embedder())
        uploaded = 0
        for filename, (title, document_type, category) in SAMPLE_DOCUMENTS.items():
            if repo.get_by_filename(filename) is not None:
                print(f"skip   {filename} (already loaded)")
                continue
            data = (KNOWLEDGE_BASE_DIR / filename).read_bytes()
            service.upload(filename, data, title, document_type, category)
            uploaded += 1
            print(f"loaded {filename}")
        print(f"Done. {uploaded} document(s) loaded.")
        return 0
    except (AIProviderError, VectorStoreError) as exc:
        print(f"Stopped: {exc}")
        return 1
    finally:
        db.close()
        chroma.close()


if __name__ == "__main__":
    raise SystemExit(main())
