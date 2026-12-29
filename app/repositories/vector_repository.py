import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.chroma import ChromaFolder
from app.core.exceptions import VectorStoreError

logger = logging.getLogger(__name__)

# ChromaDB accepts a limited number of rows in one call.
WRITE_BATCH = 500


@dataclass
class VectorRow:
    """What ChromaDB stores for one chunk. The metadata holds the document's ID and details."""

    chunk_id: int
    text: str
    metadata: dict
    vector: list[float] | None = None  # None: keep the stored vector and change only the rest


class VectorRepository:
    """The only class that reads and writes the vectors in ChromaDB.

    Each embedding model and size has a collection of its own, so vectors of different models are
    never compared. A row's ID comes from its chunk ID in PostgreSQL, so saving a chunk twice replaces it.
    """

    def __init__(self, folder: ChromaFolder, model: str, dimensions: int):
        self.folder = folder
        self.model = model
        self.dimensions = dimensions
        self.collection_name = "knowledge-" + re.sub(r"[^a-zA-Z0-9]+", "-", f"{model}-{dimensions}").strip("-")
        self._collection = None
        self._client = None

    def count(self) -> int:
        return self._call("count", lambda c: c.count())

    def upsert(self, rows: list[VectorRow]) -> None:
        """Add rows, or replace the ones with the same chunk ID."""
        new = [row for row in rows if row.vector is not None]
        kept = [row for row in rows if row.vector is None]
        for batch in _batches(new):
            self._call(
                "upsert",
                lambda c, b=batch: c.upsert(
                    ids=[_id(r.chunk_id) for r in b],
                    embeddings=[r.vector for r in b],
                    documents=[r.text for r in b],
                    metadatas=[{**r.metadata, "chunk_id": r.chunk_id} for r in b],
                ),
            )
        for batch in _batches(kept):
            self._call(
                "update",
                lambda c, b=batch: c.update(
                    ids=[_id(r.chunk_id) for r in b],
                    metadatas=[{**r.metadata, "chunk_id": r.chunk_id} for r in b],
                ),
            )

    def search(
        self,
        vector: list[float],
        limit: int,
        category: str | None = None,
        document_types: Sequence[str] | None = None,
        document_id: int | None = None,
    ) -> dict[int, float]:
        """The chunk IDs closest in meaning, best first, each with its cosine similarity."""
        filters: list[dict] = []
        if category:
            filters.append({"category": category})
        if document_types:
            filters.append({"document_type": {"$in": list(document_types)}})
        if document_id is not None:
            filters.append({"document_id": document_id})
        where = {"$and": filters} if len(filters) > 1 else filters[0] if filters else None
        found = self._call(
            "query",
            lambda c: c.query(
                query_embeddings=[vector], n_results=limit, where=where, include=["metadatas", "distances"]
            ),
        )
        return {
            int(metadata["chunk_id"]): 1.0 - distance
            for metadata, distance in zip(found["metadatas"][0], found["distances"][0])
        }

    def stored(self, document_id: int | None = None) -> dict[int, dict]:
        """The metadata of every saved chunk, or of one document's chunks, by chunk ID."""
        where = None if document_id is None else {"document_id": document_id}
        found = self._call("get", lambda c: c.get(where=where, include=["metadatas"]))
        return {int(metadata["chunk_id"]): dict(metadata) for metadata in found["metadatas"]}

    def delete_chunks(self, chunk_ids: list[int]) -> None:
        for batch in _batches(chunk_ids):
            self._call("delete", lambda c, b=batch: c.delete(ids=[_id(i) for i in b]))

    def delete_document(self, document_id: int) -> None:
        self._call("delete", lambda c: c.delete(where={"document_id": document_id}))

    def _call(self, action: str, run):
        try:
            return run(self._open())
        except VectorStoreError:
            raise
        except Exception as exc:
            # The type only: the message can repeat document text.
            logger.error("ChromaDB %s failed: %s", action, type(exc).__name__)
            raise VectorStoreError("The vector database did not answer.") from exc

    def _open(self):
        client = self.folder.client()
        if self._collection is None or client is not self._client:
            self._collection = client.get_or_create_collection(
                self.collection_name,
                embedding_function=None,  # vectors always come from the app's own embedder
                configuration={"hnsw": {"space": "cosine"}},
                metadata={"embedding_model": self.model, "dimensions": self.dimensions},
            )
            self._client = client
        return self._collection


def _id(chunk_id: int) -> str:
    return f"chunk-{chunk_id}"


def _batches(items: list) -> list[list]:
    return [items[start : start + WRITE_BATCH] for start in range(0, len(items), WRITE_BATCH)]
