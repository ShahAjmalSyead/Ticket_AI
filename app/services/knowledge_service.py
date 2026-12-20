from pathlib import Path

from app.core.exceptions import (
    FileTooLargeError,
    InvalidDocumentError,
    KnowledgeDocumentNotFoundError,
)
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument
from app.repositories.knowledge_repository import KnowledgeRepository
from app.services.chunking import chunk_text
from app.services.text_extraction import extract_text

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


class KnowledgeService:
    """Stores company documents: reads the file, splits it into chunks, saves everything."""

    def __init__(self, repo: KnowledgeRepository):
        self.repo = repo

    def upload(
        self,
        filename: str,
        data: bytes,
        title: str,
        document_type: str,
        category: str,
    ) -> KnowledgeDocument:
        if not data:
            raise InvalidDocumentError("The file is empty")
        if len(data) > MAX_UPLOAD_BYTES:
            raise FileTooLargeError("The file is larger than 5 MB")

        # Keep only the file name, never a folder path from the client.
        safe_name = Path(filename or "").name[:255]
        text = extract_text(safe_name, data)  # raises if the type is unsupported
        chunks = chunk_text(text)
        if not chunks:
            raise InvalidDocumentError("No readable text was found in the file")

        document = KnowledgeDocument(
            title=title,
            filename=safe_name,
            document_type=document_type,
            category=category,
            chunk_count=len(chunks),
            chunks=[
                KnowledgeChunk(chunk_index=index, content=content)
                for index, content in enumerate(chunks)
            ],
        )
        return self.repo.add(document)

    def list(self) -> list[KnowledgeDocument]:
        return self.repo.get_all()

    def delete(self, document_id: int) -> None:
        document = self.repo.get_by_id(document_id)
        if document is None:
            raise KnowledgeDocumentNotFoundError(document_id)
        self.repo.delete(document)
