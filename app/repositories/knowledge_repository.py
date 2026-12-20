from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeChunk, KnowledgeDocument, KnowledgeEmbedding


class KnowledgeRepository:
    """The only class that reads and writes the knowledge document tables."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, document: KnowledgeDocument) -> KnowledgeDocument:
        self.db.add(document)
        self.db.commit()
        self.db.refresh(document)
        return document

    def get_all(self) -> list[KnowledgeDocument]:
        return self.db.query(KnowledgeDocument).order_by(KnowledgeDocument.id).all()

    def get_by_id(self, document_id: int) -> KnowledgeDocument | None:
        return self.db.get(KnowledgeDocument, document_id)

    def get_by_filename(self, filename: str) -> KnowledgeDocument | None:
        return self.db.query(KnowledgeDocument).filter(KnowledgeDocument.filename == filename).first()

    def delete(self, document: KnowledgeDocument) -> None:
        # Chunks are removed by the database (ON DELETE CASCADE) and by the ORM relationship.
        self.db.delete(document)
        self.db.commit()

    def search_corpus(
        self, category: str | None = None, document_type: str | None = None
    ) -> list[tuple[KnowledgeChunk, KnowledgeDocument, list[float] | None]]:
        """Every chunk that matches the filters, with its document and its vector (or None)."""
        query = (
            self.db.query(KnowledgeChunk, KnowledgeDocument, KnowledgeEmbedding.vector)
            .join(KnowledgeDocument, KnowledgeChunk.document_id == KnowledgeDocument.id)
            .outerjoin(KnowledgeEmbedding, KnowledgeEmbedding.chunk_id == KnowledgeChunk.id)
        )
        if category:
            query = query.filter(KnowledgeDocument.category == category)
        if document_type:
            query = query.filter(KnowledgeDocument.document_type == document_type)
        return query.order_by(KnowledgeChunk.id).all()

    def chunks_without_embedding(self) -> list[KnowledgeChunk]:
        """Chunks saved before embeddings existed. They are filled in by the backfill step."""
        return (
            self.db.query(KnowledgeChunk)
            .outerjoin(KnowledgeEmbedding, KnowledgeEmbedding.chunk_id == KnowledgeChunk.id)
            .filter(KnowledgeEmbedding.chunk_id.is_(None))
            .order_by(KnowledgeChunk.id)
            .all()
        )

    def save_embeddings(self, chunks: list[KnowledgeChunk], model: str, vectors: list[list[float]]) -> None:
        for chunk, vector in zip(chunks, vectors):
            chunk.embedding = KnowledgeEmbedding(chunk_id=chunk.id, model=model, vector=vector)
        self.db.commit()
