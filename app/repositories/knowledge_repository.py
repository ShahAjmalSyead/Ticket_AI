from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeChunk, KnowledgeDocument


class KnowledgeRepository:
    """The only class that reads and writes the knowledge document tables."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, document: KnowledgeDocument) -> None:
        """Not saved until commit(), so the caller can write the vectors first."""
        self.db.add(document)

    def flush(self) -> None:
        self.db.flush()

    def commit(self) -> None:
        self.db.commit()

    def rollback(self) -> None:
        self.db.rollback()

    def get_all(self) -> list[KnowledgeDocument]:
        return self.db.query(KnowledgeDocument).order_by(KnowledgeDocument.id).all()

    def get_by_id(self, document_id: int) -> KnowledgeDocument | None:
        return self.db.get(KnowledgeDocument, document_id)

    def has_documents(self) -> bool:
        return self.db.query(KnowledgeDocument.id).first() is not None

    def get_by_filename(self, filename: str) -> KnowledgeDocument | None:
        return self.db.query(KnowledgeDocument).filter(KnowledgeDocument.filename == filename).first()

    def get_by_content_hash(self, content_hash: str) -> KnowledgeDocument | None:
        with self.db.no_autoflush:
            return self.db.query(KnowledgeDocument).filter(KnowledgeDocument.content_hash == content_hash).first()

    def chunk_ids(self) -> set[int]:
        return set(self.db.scalars(select(KnowledgeChunk.id)))

    def delete(self, document: KnowledgeDocument) -> None:
        # Chunks are removed by the database (ON DELETE CASCADE) and by the ORM relationship.
        self.db.delete(document)
        self.db.commit()

    def index_version(self) -> str:
        """Changes with every upload, update and delete, so old cached searches stop matching.

        It is read from the database, not kept in the cache. That way it is right even when the change
        came from another process or the cache was down at the time.
        """
        documents, newest_id, created, updated = self.db.execute(
            select(
                func.count(),
                func.max(KnowledgeDocument.id),
                func.max(KnowledgeDocument.created_at),
                func.max(KnowledgeDocument.updated_at),
            ).select_from(KnowledgeDocument)
        ).one()
        times = [int(time.timestamp() * 1_000_000) if time else 0 for time in (created, updated)]
        return f"{documents}-{newest_id or 0}-{times[0]}-{times[1]}"

    def search_corpus(
        self,
        category: str | None = None,
        document_types: Sequence[str] | None = None,
        document_id: int | None = None,
    ) -> list[tuple[KnowledgeChunk, KnowledgeDocument]]:
        """Every chunk that matches the filters, with its document."""
        query = self.db.query(KnowledgeChunk, KnowledgeDocument).join(
            KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id
        )
        if category:
            query = query.filter(KnowledgeDocument.category == category)
        if document_types:
            query = query.filter(KnowledgeDocument.document_type.in_(document_types))
        if document_id is not None:
            query = query.filter(KnowledgeDocument.id == document_id)
        return query.order_by(KnowledgeChunk.id).all()
