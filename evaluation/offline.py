"""Vectors without the internet, for automated tests and prepared-answer evaluations.

The running app never uses this. It is how the app made its vectors before Gemini and ChromaDB. The vectors only compare words, not meaning, and they are kept in a
collection of their own, so they are never mixed with Gemini vectors.
"""

import hashlib
import math
import tempfile
import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from app.core.chroma import ChromaFolder
from app.repositories.vector_repository import VectorRepository
from app.services.text_processing import tokenize


class HashingEmbedder:
    """Every word (and pair of words) adds to one of 512 positions, so texts with the same words are similar."""

    name = "offline-hashing"
    dimensions = 512
    min_similarity = 0.35

    def embed_documents(self, title: str, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        words = tokenize(text)
        vector = [0.0] * self.dimensions
        for feature in words + [f"{a} {b}" for a, b in zip(words, words[1:])]:
            digest = int.from_bytes(hashlib.blake2b(feature.encode(), digest_size=8).digest(), "big")
            vector[digest % self.dimensions] += 1.0 if (digest >> 63) == 0 else -1.0
        length = math.sqrt(sum(value * value for value in vector))
        if not length:
            return [1.0] + vector[1:]  # ChromaDB cannot compare a vector of zeros
        return [value / length for value in vector]


@contextmanager
def temporary_vectors(embedder) -> Iterator[VectorRepository]:
    """A ChromaDB in a temporary folder, deleted afterwards."""
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as path:
        folder = ChromaFolder(path)
        try:
            yield VectorRepository(folder, f"{embedder.name}-{uuid.uuid4().hex[:8]}", embedder.dimensions)
        finally:
            folder.close()
