from sqlalchemy.orm import Session

from app.models.knowledge import KnowledgeDocument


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

    def delete(self, document: KnowledgeDocument) -> None:
        # Chunks are removed by the database (ON DELETE CASCADE) and by the ORM relationship.
        self.db.delete(document)
        self.db.commit()
