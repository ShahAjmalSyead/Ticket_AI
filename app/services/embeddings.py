from typing import Protocol


class Embedder(Protocol):
    """Turns text into vectors, so that texts with a similar meaning get similar vectors.

    Documents and questions must use the same model and size, or their vectors cannot be compared.
    """

    name: str
    dimensions: int
    # Cosine similarity from which a passage counts as related to a question. Every model has its own scale.
    min_similarity: float

    def embed_documents(self, title: str, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def embed_in_batches(embedder: Embedder, title: str, texts: list[str], batch_size: int) -> list[list[float]]:
    """Embed the chunks of one document in groups, so large uploads do not send one huge request."""
    if batch_size < 1:
        raise ValueError("batch_size must be at least 1")
    vectors: list[list[float]] = []
    for start in range(0, len(texts), batch_size):
        vectors.extend(embedder.embed_documents(title, texts[start : start + batch_size]))
    return vectors
