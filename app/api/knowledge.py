from collections.abc import Callable

from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.api.access import require_staff
from app.api.dependencies import enforce_rate_limit, get_embedder, get_retriever, get_vectors
from app.core.database import get_db
from app.core.exceptions import (
    AIProviderError,
    DuplicateDocumentError,
    FileTooLargeError,
    InvalidDocumentError,
    KnowledgeDocumentNotFoundError,
    UnsupportedFileTypeError,
    VectorStoreError,
)
from app.models.knowledge import KnowledgeDocument
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.vector_repository import VectorRepository
from app.schemas.knowledge import DocumentCategory, DocumentType, KnowledgeDocumentResponse
from app.schemas.search import SearchRequest, SearchResponse, SearchResult
from app.services.embeddings import Embedder
from app.services.knowledge_service import MAX_UPLOAD_BYTES, KnowledgeService
from app.services.retrieval import HybridRetriever

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"], dependencies=[Depends(require_staff)])


def get_knowledge_service(
    db: Session = Depends(get_db),
    vectors: VectorRepository = Depends(get_vectors),
    embedder: Embedder = Depends(get_embedder),
) -> KnowledgeService:
    return KnowledgeService(KnowledgeRepository(db), vectors, embedder)


def _save(change: Callable[[], KnowledgeDocument]) -> KnowledgeDocument:
    """Run an upload or an update, and turn its errors into answers. Nothing was saved when one is raised."""
    try:
        return change()
    except KnowledgeDocumentNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except DuplicateDocumentError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except UnsupportedFileTypeError as exc:
        raise HTTPException(status_code=415, detail=str(exc))
    except FileTooLargeError as exc:
        raise HTTPException(status_code=413, detail=str(exc))
    except InvalidDocumentError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    except AIProviderError as exc:
        raise HTTPException(status_code=502, detail=f"The document was not saved. {exc}")
    except VectorStoreError as exc:
        raise HTTPException(status_code=503, detail=f"The document was not saved. {exc}")


@router.post(
    "/documents",
    response_model=KnowledgeDocumentResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_rate_limit)],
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
    return _save(lambda: service.upload(file.filename or "", data, title, document_type, category))


@router.patch(
    "/documents/{document_id}",
    response_model=KnowledgeDocumentResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def update_document(
    document_id: int,
    file: UploadFile | None = File(None),
    title: str | None = Form(None, min_length=1, max_length=200),
    document_type: DocumentType | None = Form(None),
    category: DocumentCategory | None = Form(None),
    service: KnowledgeService = Depends(get_knowledge_service),
):
    """Replace the file, change the details, or both. Fields that are not sent stay as they are."""
    data = file.file.read(MAX_UPLOAD_BYTES + 1) if file else None
    filename = file.filename if file else None
    return _save(lambda: service.update(document_id, filename, data, title, document_type, category))


@router.get("/documents", response_model=list[KnowledgeDocumentResponse])
def list_documents(service: KnowledgeService = Depends(get_knowledge_service)):
    return service.list()


@router.post(
    "/search",
    response_model=SearchResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def search_knowledge(body: SearchRequest, retriever: HybridRetriever = Depends(get_retriever)):
    """Hybrid search: by meaning in ChromaDB and by keywords. Returns the best passages with their document."""
    result = retriever.search(
        body.query,
        top_k=body.top_k,
        category=body.category,
        document_type=body.document_type,
        document_id=body.document_id,
    )
    return SearchResponse(
        query=result.query,
        rewritten_query=result.rewritten_query,
        cache_hit=result.cache_hit,
        semantic=result.semantic,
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
    except VectorStoreError as exc:
        raise HTTPException(status_code=503, detail=f"The document was not deleted. {exc}")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
