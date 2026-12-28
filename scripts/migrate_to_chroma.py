"""Make ChromaDB match the documents in PostgreSQL, then check it. Safe to run again at any time.

Usage (from the project folder, with the app stopped, because only one program may use ChromaDB at a time):
    python scripts/migrate_to_chroma.py
    python scripts/migrate_to_chroma.py --drop-old-vectors

Run it once after upgrading from a version that kept vectors in PostgreSQL, after a change of
EMBEDDING_MODEL or EMBEDDING_DIMENSIONS, and when the app reports chunks without a vector.
Every chunk is embedded again with Gemini. The old vectors are never copied: they come from another
method and cannot be compared with these. Documents, chunks and their IDs are not changed.

--drop-old-vectors also deletes the old table knowledge_embeddings, but only when every check passed.
"""

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from sqlalchemy import inspect, text  # noqa: E402

import app.main  # noqa: E402,F401  (registers every database table)
from app.api.dependencies import get_embedder, get_vectors  # noqa: E402
from app.core.chroma import chroma  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.exceptions import AIProviderError, VectorStoreError  # noqa: E402
from app.core.migrations import init_database  # noqa: E402
from app.repositories.knowledge_repository import KnowledgeRepository  # noqa: E402
from app.repositories.vector_repository import VectorRepository  # noqa: E402
from app.services.embeddings import Embedder  # noqa: E402
from app.services.knowledge_service import KnowledgeService  # noqa: E402

OLD_TABLE = "knowledge_embeddings"


def check(repo: KnowledgeRepository, vectors: VectorRepository, embedder: Embedder) -> list[str]:
    """What is wrong, as one line per problem. Empty when every document is stored and can be found."""
    problems = []
    if repo.chunk_ids() != vectors.stored().keys():
        problems.append("ChromaDB does not have exactly the chunks that PostgreSQL has.")
    for document in repo.get_all():
        if not document.chunks:
            continue
        chunk = document.chunks[0]
        found = vectors.search(embedder.embed_query(chunk.content[:300]), 5, document_id=document.id)
        if chunk.id not in found:
            problems.append(f"Document {document.id} cannot be found by its own text.")
    return problems


def main() -> int:
    parser = argparse.ArgumentParser(description="Make ChromaDB match the documents in PostgreSQL.")
    parser.add_argument("--drop-old-vectors", action="store_true", help=f"delete the old table {OLD_TABLE}")
    options = parser.parse_args()

    init_database(engine)
    embedder, vectors = get_embedder(), get_vectors()
    try:
        with SessionLocal() as db:
            repo = KnowledgeRepository(db)
            report = KnowledgeService(repo, vectors, embedder).sync_vectors()
            print(f"Model:      {embedder.name}, {embedder.dimensions} numbers per vector")
            print(f"Collection: {vectors.collection_name} in {chroma.path}")
            print(f"Documents:  {report.documents} with {report.chunks} chunks")
            print(f"Embedded:   {report.embedded} new or changed, {report.removed} old removed")
            problems = check(repo, vectors, embedder)
    except (AIProviderError, VectorStoreError) as exc:
        print(f"Stopped: {exc}\nNothing was lost. Run the script again to continue.")
        return 1
    finally:
        chroma.close()
    if problems:
        print("Checks FAILED:", *problems, sep="\n  ")
        return 1
    print("Checks passed: every chunk has a vector and every document can be found.")

    if inspect(engine).has_table(OLD_TABLE):
        if options.drop_old_vectors:
            with engine.begin() as connection:
                connection.execute(text(f"DROP TABLE {OLD_TABLE}"))
            print(f"The old table {OLD_TABLE} was deleted.")
        else:
            print(f"The old table {OLD_TABLE} is kept but no longer used. Delete it with --drop-old-vectors.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
