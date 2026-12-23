"""Load the sample knowledge documents into the database (safe to run more than once).

Usage (from the project folder):
    python scripts/seed_knowledge.py
"""

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.core.database import Base, SessionLocal, engine  # noqa: E402
from app.models import knowledge as _knowledge_model  # noqa: E402,F401
from app.models import trace as _trace_model  # noqa: E402,F401
from app.repositories.knowledge_repository import KnowledgeRepository  # noqa: E402
from app.services.knowledge_service import KnowledgeService  # noqa: E402
from app.services.sample_knowledge import KNOWLEDGE_BASE_DIR, SAMPLE_DOCUMENTS  # noqa: E402


def main() -> None:
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        repo = KnowledgeRepository(db)
        service = KnowledgeService(repo)
        uploaded = 0
        for filename, (title, document_type, category) in SAMPLE_DOCUMENTS.items():
            if repo.get_by_filename(filename) is not None:
                print(f"skip   {filename} (already loaded)")
                continue
            data = (KNOWLEDGE_BASE_DIR / filename).read_bytes()
            service.upload(filename, data, title, document_type, category)
            uploaded += 1
            print(f"loaded {filename}")
        # Fill in vectors for any chunks saved before embeddings existed.
        filled = service.backfill_embeddings()
        print(f"Done. {uploaded} document(s) loaded, {filled} chunk(s) embedded.")
    finally:
        db.close()


if __name__ == "__main__":
    main()
