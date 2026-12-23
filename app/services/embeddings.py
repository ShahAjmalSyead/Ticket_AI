import hashlib
import math
from typing import Protocol

from app.services.text_processing import tokenize

DEFAULT_DIMENSIONS = 512


class Embedder(Protocol):
    """Turns texts into fixed-length vectors. Similar texts get similar vectors."""

    name: str
    dimensions: int

    def embed(self, texts: list[str]) -> list[list[float]]: ...


class LocalHashingEmbedder:
    """Offline embedder: no API calls, no cost, no model download.

    Each word and each pair of neighbouring words is hashed to one of `dimensions`
    buckets (with a sign), then the vector is normalised to length 1. Texts that share
    words and word pairs point in similar directions, so cosine similarity works as a
    vector search.

    It is a lexical-style embedding, not a neural one. A provider embedding model can be
    plugged in by implementing the same `Embedder` interface.
    """

    name = "local-hashing-512"

    def __init__(self, dimensions: int = DEFAULT_DIMENSIONS):
        self.dimensions = dimensions

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [self._embed_one(text) for text in texts]

    def _embed_one(self, text: str) -> list[float]:
        words = tokenize(text)
        features = words + [f"{a} {b}" for a, b in zip(words, words[1:])]
        vector = [0.0] * self.dimensions
        for feature in features:
            digest = int.from_bytes(hashlib.blake2b(feature.encode(), digest_size=8).digest(), "big")
            bucket = digest % self.dimensions
            sign = 1.0 if (digest >> 63) == 0 else -1.0
            vector[bucket] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector


def embed_in_batches(embedder: Embedder, texts: list[str], batch_size: int) -> list[list[float]]:
    """Embed many texts in groups, so large uploads do not send one huge request."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        vectors.extend(embedder.embed(texts[start : start + batch_size]))
    return vectors


def cosine_similarity(a: list[float], b: list[float]) -> float:
    if not a or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    norm_a = math.sqrt(sum(x * x for x in a))
    norm_b = math.sqrt(sum(y * y for y in b))
    return dot / (norm_a * norm_b) if norm_a and norm_b else 0.0
