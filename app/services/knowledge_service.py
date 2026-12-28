import hashlib
import logging
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from app.core.config import settings
from app.core.exceptions import (
    DuplicateDocumentError,
    FileTooLargeError,
    InvalidDocumentError,
    KnowledgeDocumentNotFoundError,
    VectorStoreError,
)
from app.models.knowledge import KnowledgeChunk, KnowledgeDocument, text_fingerprint
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.vector_repository import VectorRepository, VectorRow
from app.services.chunking import chunk_text
from app.services.embeddings import Embedder, embed_in_batches
from app.services.text_extraction import extract_text

logger = logging.getLogger(__name__)

MAX_UPLOAD_BYTES = 5 * 1024 * 1024  # 5 MB


@dataclass
class SyncReport:
    """What sync_vectors() did."""

    documents: int = 0
    chunks: int = 0
    embedded: int = 0
    removed: int = 0


class KnowledgeService:
    """Stores company documents: reads the file, splits it into chunks, embeds the chunks, saves everything.

    PostgreSQL holds the documents and the text of their chunks. ChromaDB holds the vectors. The vectors are
    written before PostgreSQL commits, so a document that could not be embedded is never half saved.
    """

    def __init__(
        self,
        repo: KnowledgeRepository,
        vectors: VectorRepository,
        embedder: Embedder,
        batch_size: int | None = None,
    ):
        self.repo = repo
        self.vectors = vectors
        self.embedder = embedder
        self.batch_size = batch_size or settings.embedding_batch_size

    def upload(
        self,
        filename: str,
        data: bytes,
        title: str,
        document_type: str,
        category: str,
    ) -> KnowledgeDocument:
        title = _clean_title(title)
        safe_name, chunks = _read_chunks(filename, data)
        document = KnowledgeDocument(title=title, document_type=document_type, category=category)
        self._set_text(document, safe_name, chunks)
        self.repo.add(document)
        self._save(document)
        return document

    def update(
        self,
        document_id: int,
        filename: str | None = None,
        data: bytes | None = None,
        title: str | None = None,
        document_type: str | None = None,
        category: str | None = None,
    ) -> KnowledgeDocument:
        """Change a document's details, its file, or both. Its ID stays, and only changed text is embedded again."""
        document = self._get(document_id)
        new_title = None if title is None else _clean_title(title)
        new_text = None if data is None else _read_chunks(filename or "", data)
        if new_text is not None:
            self._set_text(document, *new_text)
        document.title = new_title or document.title
        document.document_type = document_type or document.document_type
        document.category = category or document.category
        document.mark_updated()
        self._save(document)
        return document

    def list(self) -> list[KnowledgeDocument]:
        return self.repo.get_all()

    def delete(self, document_id: int) -> None:
        """The vectors go first: if ChromaDB fails, the document stays and can be deleted again."""
        document = self._get(document_id)
        self.vectors.delete_document(document_id)
        self.repo.delete(document)

    def sync_vectors(self) -> SyncReport:
        """Make ChromaDB match the documents in PostgreSQL. Safe to run again at any time.

        Chunks without a vector, or whose text changed, are embedded. Vectors of deleted chunks are removed.
        """
        report = SyncReport()
        stored = self.vectors.stored()
        for document in self.repo.get_all():
            report.documents += 1
            report.chunks += len(document.chunks)
            report.embedded += self._write_vectors(document, stored)
        known = self.repo.chunk_ids()
        orphans = [chunk_id for chunk_id in stored if chunk_id not in known]
        self.vectors.delete_chunks(orphans)
        report.removed = len(orphans)
        return report

    def _get(self, document_id: int) -> KnowledgeDocument:
        document = self.repo.get_by_id(document_id)
        if document is None:
            raise KnowledgeDocumentNotFoundError(document_id)
        return document

    def _set_text(self, document: KnowledgeDocument, filename: str, chunks: list[str]) -> None:
        """Put the text in the document. Chunks keep their ID where the document already has one."""
        fingerprint = text_fingerprint(chunks)
        same = self.repo.get_by_content_hash(fingerprint)
        if same is not None and same is not document:
            raise DuplicateDocumentError(same.title)
        document.filename = filename
        document.content_hash = fingerprint
        document.chunk_count = len(chunks)
        for chunk, content in zip(document.chunks, chunks):
            chunk.content = content
        del document.chunks[len(chunks) :]
        for index in range(len(document.chunks), len(chunks)):
            document.chunks.append(KnowledgeChunk(chunk_index=index, content=chunks[index]))

    def _save(self, document: KnowledgeDocument) -> None:
        """Write the vectors, then commit both. Nothing is saved when either part fails."""
        is_new = document.id is None
        document_id = None
        stored: dict[int, dict] = {}
        try:
            self.repo.flush()  # gives new chunks their ID, which their vectors need
            document_id = document.id
            stored = {} if is_new else self.vectors.stored(document_id)
            self._write_vectors(document, stored)
            self.repo.commit()
        except Exception:
            self.repo.rollback()
            if is_new and document_id is not None:
                self._remove_quietly(lambda: self.vectors.delete_document(document_id), document_id)
            raise
        current = {chunk.id for chunk in document.chunks}
        old = [chunk_id for chunk_id in stored if chunk_id not in current]
        self._remove_quietly(lambda: self.vectors.delete_chunks(old), document_id)

    @staticmethod
    def _remove_quietly(remove: Callable[[], None], document_id: int | None) -> None:
        """Searches ignore vectors without a chunk, and the next sync removes them, so a failure is only logged."""
        try:
            remove()
        except VectorStoreError:
            logger.warning("Old vectors of document %s were not removed.", document_id)

    def _write_vectors(self, document: KnowledgeDocument, stored: dict[int, dict]) -> int:
        """Save the chunks whose text or details differ from `stored`. Returns how many were embedded."""
        changed, moved = [], []
        for chunk in document.chunks:
            metadata = _metadata(document, chunk)
            saved = {k: v for k, v in stored.get(chunk.id, {}).items() if k != "chunk_id"}
            if saved.get("content_hash") != metadata["content_hash"]:
                changed.append(VectorRow(chunk.id, chunk.content, metadata))
            elif saved != metadata:
                moved.append(VectorRow(chunk.id, chunk.content, metadata))
        vectors = embed_in_batches(self.embedder, document.title, [r.text for r in changed], self.batch_size)
        for row, vector in zip(changed, vectors, strict=True):
            row.vector = vector
        self.vectors.upsert(changed + moved)
        return len(changed)


def _metadata(document: KnowledgeDocument, chunk: KnowledgeChunk) -> dict:
    return {
        "document_id": document.id,
        "chunk_index": chunk.chunk_index,
        "title": document.title,
        "filename": document.filename,
        "document_type": document.document_type,
        "category": document.category,
        # The title is part of the text that is embedded, so a new title needs new vectors.
        "content_hash": hashlib.sha256(f"{document.title}\n{chunk.content}".encode()).hexdigest(),
    }


def _clean_title(title: str) -> str:
    title = title.replace("\x00", "").strip()
    if not title:
        raise InvalidDocumentError("The title is empty")
    return title


def _read_chunks(filename: str, data: bytes) -> tuple[str, list[str]]:
    """The safe file name and the text of an uploaded file, split into chunks."""
    if not data:
        raise InvalidDocumentError("The file is empty")
    if len(data) > MAX_UPLOAD_BYTES:
        raise FileTooLargeError("The file is larger than 5 MB")
    # Keep only the file name, never a folder path from the client.
    safe_name = Path((filename or "").replace("\x00", "")).name[:255]
    chunks = chunk_text(extract_text(safe_name, data))  # raises if the type is unsupported
    if not chunks:
        raise InvalidDocumentError("No readable text was found in the file")
    return safe_name, chunks
