from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints


Category = Literal["Technical", "Billing", "Account", "General"]
DocumentType = Literal["FAQ", "Troubleshooting", "Policy", "Product Doc", "Resolved Ticket"]


class SearchRequest(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]
    top_k: int = Field(default=5, ge=1, le=20)
    category: Category | None = None
    document_type: DocumentType | None = None
    document_id: int | None = None


class SearchResult(BaseModel):
    chunk_id: int
    document_id: int
    title: str
    filename: str
    document_type: str
    category: str
    chunk_index: int
    rerank_score: float
    coverage: float
    keyword_score: float
    vector_score: float
    excerpt: str


class SearchResponse(BaseModel):
    query: str
    rewritten_query: str
    cache_hit: bool
    # False when Gemini or ChromaDB did not answer, so only keywords were used.
    semantic: bool
    results: list[SearchResult]
