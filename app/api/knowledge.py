from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.access import require_staff
from app.api.dependencies import enforce_rate_limit, get_cache_dependency, get_embedder
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import (
    FileTooLargeError,
    InvalidDocumentError,
    KnowledgeDocumentNotFoundError,
    UnsupportedFileTypeError,
)
from app.repositories.knowledge_repository import KnowledgeRepository
from app.schemas.knowledge import DocumentCategory, DocumentType, KnowledgeDocumentResponse
from app.schemas.search import SearchRequest, SearchResponse, SearchResult
from app.services.cache import CacheBackend
from app.services.embeddings import Embedder
from app.services.knowledge_service import MAX_UPLOAD_BYTES, KnowledgeService
from app.services.retrieval import HybridRetriever

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"], dependencies=[Depends(require_staff)])


def get_knowledge_service(
    db: Session = Depends(get_db),
    embedder: Embedder = Depends(get_embedder),
) -> KnowledgeService:
    return KnowledgeService(KnowledgeRepository(db), embedder=embedder)


@router.post(
    "/documents",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
)
def upload_document(
    file: UploadFile = File(...),
    title: str = Form(..., min_length=1, max_length=200),
    document_type: DocumentType = Form(...),
    category: DocumentCategory = Form(...),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    # Read at most one byte over the limit, so a huge upload is never fully loaded.
    data = file.file.read(MAX_UPLOAD_BYTES + 1)
    try:
        return service.upload(file.filename or "", data, title, document_type, category)
    except UnsupportedFileTypeError as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except FileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except InvalidDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/documents", response_model=list[KnowledgeDocumentResponse])
def list_documents(service: KnowledgeService = Depends(get_knowledge_service)):
    return service.list()


@router.post(
    "/search",
    response_model=SearchResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def search_knowledge(
    body: SearchRequest,
    db: Session = Depends(get_db),
    cache: CacheBackend = Depends(get_cache_dependency),
    embedder: Embedder = Depends(get_embedder),
):
    """Hybrid search (keyword + vector, reranked). Returns the best passages with their source document."""
    retriever = HybridRetriever(
        KnowledgeRepository(db), embedder, cache, cache_ttl_seconds=settings.cache_ttl_seconds
    )
    result = retriever.search(
        body.query,
        top_k=body.top_k,
        category=body.category,
        document_type=body.document_type,
    )
    return SearchResponse(
        query=result.query,
        rewritten_query=result.rewritten_query,
        cache_hit=result.cache_hit,
        results=[
            SearchResult(
                chunk_id=c.chunk_id,
                document_id=c.document_id,
                title=c.title,
                filename=c.filename,
                document_type=c.document_type,
                category=c.category,
                chunk_index=c.chunk_index,
                rerank_score=c.rerank_score,
                coverage=c.coverage,
                keyword_score=c.keyword_score,
                vector_score=c.vector_score,
                excerpt=c.content[:300],
            )
            for c in result.candidates
        ],
    )


@router.delete("/documents/{document_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_document(
    document_id: int,
    service: KnowledgeService = Depends(get_knowledge_service),
):
    try:
        service.delete(document_id)
    except KnowledgeDocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    return Response(status_code=status.HTTP_204_NO_CONTENT)
