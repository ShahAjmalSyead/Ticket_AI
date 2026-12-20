from fastapi import APIRouter, Depends, File, Form, HTTPException, Response, UploadFile, status
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import (
    FileTooLargeError,
    InvalidDocumentError,
    KnowledgeDocumentNotFoundError,
    UnsupportedFileTypeError,
)
from app.repositories.knowledge_repository import KnowledgeRepository
from app.schemas.knowledge import DocumentCategory, DocumentType, KnowledgeDocumentResponse
from app.services.knowledge_service import MAX_UPLOAD_BYTES, KnowledgeService

router = APIRouter(prefix="/api/knowledge", tags=["knowledge"])


def get_knowledge_service(db: Session = Depends(get_db)) -> KnowledgeService:
    return KnowledgeService(KnowledgeRepository(db))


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
