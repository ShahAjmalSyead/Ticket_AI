from pathlib import Path

from app.core.config import settings
from app.core.exceptions import (
    FileTooLargeError,
    InvalidDocumentError,
    KnowledgeDocumentNotFoundError,
)
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument, KnowledgeEmbedding
from app.repositories.knowledge_repository import KnowledgeRepository
from app.services.cache import CacheBackend, bump_index_version, get_cache
from app.services.chunking import chunk_text
from app.services.embeddings import Embedder, LocalHashingEmbedder, embed_in_batches
from app.services.text_extraction import extract_text

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


class KnowledgeService:
    """Stores company documents: reads the file, splits it into chunks, embeds the chunks, saves everything."""

    def __init__(
        self,
        repo: KnowledgeRepository,
        embedder: Embedder | None = None,
        cache: CacheBackend | None = None,
        batch_size: int | None = None,
    ):
        self.repo = repo
        self.embedder = embedder or LocalHashingEmbedder()
        self.cache = cache or get_cache()
        self.batch_size = batch_size or settings.embedding_batch_size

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

        vectors = embed_in_batches(self.embedder, chunks, self.batch_size)
        document = KnowledgeDocument(
            title=title,
            filename=safe_name,
            document_type=document_type,
            category=category,
            chunk_count=len(chunks),
            chunks=[
                KnowledgeChunk(
                    chunk_index=index,
                    content=content,
                    embedding=KnowledgeEmbedding(model=self.embedder.name, vector=vector),
                )
                for index, (content, vector) in enumerate(zip(chunks, vectors))
            ],
        )
        saved = self.repo.add(document)
        self._index_changed()
        return saved

    def list(self) -> list[KnowledgeDocument]:
        return self.repo.get_all()

    def delete(self, document_id: int) -> None:
        document = self.repo.get_by_id(document_id)
        if document is None:
            raise KnowledgeDocumentNotFoundError(document_id)
        self.repo.delete(document)
        self._index_changed()

    def backfill_embeddings(self) -> int:
        """Embed chunks that were saved before embeddings existed. Returns how many were done."""
        missing = self.repo.chunks_without_embedding()
        if not missing:
            return 0
        vectors = embed_in_batches(self.embedder, [c.content for c in missing], self.batch_size)
        self.repo.save_embeddings(missing, self.embedder.name, vectors)
        self._index_changed()
        return len(missing)

    def _index_changed(self) -> None:
        bump_index_version(self.cache)
