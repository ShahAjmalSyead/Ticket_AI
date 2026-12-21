import json

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.dependencies import enforce_rate_limit, get_cache_dependency, get_embedder
from app.api.replies import get_reply_review_service
from app.core.config import settings
from app.core.database import get_db
from app.core.encryption import EncryptionError
from app.core.exceptions import (
    AIProviderError,
    LLMConfigInvalidError,
    ProviderNotConfiguredError,
    TicketNotFoundError,
)
from app.integrations.base import AIProvider
from app.integrations.factory import build_provider, wrap_with_resilience
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.llm_config_repository import LLMConfigRepository
from app.repositories.ticket_repository import TicketRepository
from app.repositories.trace_repository import TraceRepository
from app.schemas.assist import AssistRequest, AssistResponse
from app.schemas.ticket import TicketCreate, TicketResponse, TicketUpdate
from app.services.analysis_service import AnalysisService
from app.services.cache import CacheBackend
from app.services.embeddings import Embedder
from app.services.grounded_assist_service import GroundedAssistService
from app.services.llm_config_service import LLMConfigService
from app.services.reply_review_service import ReplyReviewService
from app.services.retrieval import HybridRetriever
from app.services.ticket_service import TicketService
from app.services.tracing import parse_pricing

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


def get_ticket_service(db: Session = Depends(get_db)) -> TicketService:
    return TicketService(TicketRepository(db))


def get_ai_provider(db: Session = Depends(get_db)) -> AIProvider:
    """Builds the AI provider: the active saved config if there is one, else the .env settings.

    Tests replace this with a fake one.
    """
    try:
        service = LLMConfigService(LLMConfigRepository(db), settings.encryption_key)
        active = service.get_active()
        if active is not None:
            primary = service.build(active, settings.llm_timeout_seconds)
        else:
            primary = build_provider(settings)
        return wrap_with_resilience(primary, settings)
    except (ProviderNotConfiguredError, LLMConfigInvalidError, EncryptionError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))


@router.post("", response_model=TicketResponse, status_code=status.HTTP_201_CREATED)
def create_ticket(data: TicketCreate, service: TicketService = Depends(get_ticket_service)):
    return service.create_ticket(data)


@router.get("", response_model=list[TicketResponse])
def list_tickets(service: TicketService = Depends(get_ticket_service)):
    return service.list_tickets()


@router.get("/{ticket_id}", response_model=TicketResponse)
def get_ticket(ticket_id: int, service: TicketService = Depends(get_ticket_service)):
    try:
        return service.get_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.patch("/{ticket_id}", response_model=TicketResponse)
def update_ticket(
    ticket_id: int,
    data: TicketUpdate,
    service: TicketService = Depends(get_ticket_service),
):
    try:
        return service.update_ticket(ticket_id, data)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/{ticket_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_ticket(ticket_id: int, service: TicketService = Depends(get_ticket_service)):
    try:
        service.delete_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{ticket_id}/analyze", response_model=TicketResponse)
def analyze_ticket(
    ticket_id: int,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    cache: CacheBackend = Depends(get_cache_dependency),
    embedder: Embedder = Depends(get_embedder),
):
    retriever = HybridRetriever(
        KnowledgeRepository(db), embedder, cache, cache_ttl_seconds=settings.cache_ttl_seconds
    )
    service = AnalysisService(
        TicketRepository(db),
        provider,
        retriever,
        TraceRepository(db),
        pricing=parse_pricing(settings.llm_pricing_json),
    )
    try:
        return service.analyze_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AIProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))


def get_grounded_assist(
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    cache: CacheBackend = Depends(get_cache_dependency),
    embedder: Embedder = Depends(get_embedder),
) -> GroundedAssistService:
    retriever = HybridRetriever(
        KnowledgeRepository(db), embedder, cache, cache_ttl_seconds=settings.cache_ttl_seconds
    )
    return GroundedAssistService(
        retriever,
        provider,
        TraceRepository(db),
        top_k=settings.retrieval_top_k,
        pricing=parse_pricing(settings.llm_pricing_json),
    )


def _load_ticket_or_404(db: Session, ticket_id: int):
    ticket = TicketRepository(db).get_by_id(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
    return ticket


@router.post(
    "/{ticket_id}/assist",
    response_model=AssistResponse,
    dependencies=[Depends(enforce_rate_limit)],
)
def assist_ticket(
    ticket_id: int,
    body: AssistRequest | None = None,
    db: Session = Depends(get_db),
    service: GroundedAssistService = Depends(get_grounded_assist),
    reviews: ReplyReviewService = Depends(get_reply_review_service),
):
    """Draft a grounded reply from the knowledge base, with citations.

    Nothing is sent to the customer. The draft is saved as pending until a support
    agent approves or rejects it (see /replies).
    """
    ticket = _load_ticket_or_404(db, ticket_id)
    options = body or AssistRequest()
    result = service.assist(
        ticket.id,
        ticket.subject,
        ticket.description,
        category=options.category,
        document_type=options.document_type,
    )
    return reviews.save_draft(ticket_id, result)


@router.post(
    "/{ticket_id}/assist/stream",
    dependencies=[Depends(enforce_rate_limit)],
)
def assist_ticket_stream(
    ticket_id: int,
    body: AssistRequest | None = None,
    db: Session = Depends(get_db),
    service: GroundedAssistService = Depends(get_grounded_assist),
    reviews: ReplyReviewService = Depends(get_reply_review_service),
):
    """The same as /assist, sent as server-sent events.

    The reply is checked completely before any text is sent, so only a verified
    reply is streamed word by word. Unverified replies are not streamed as answers.
    """
    ticket = _load_ticket_or_404(db, ticket_id)
    options = body or AssistRequest()

    def events():
        result = service.assist(
            ticket.id,
            ticket.subject,
            ticket.description,
            category=options.category,
            document_type=options.document_type,
        )
        result = reviews.save_draft(ticket_id, result)
        yield _sse("status", {"status": result.status, "citations": len(result.citations)})
        text = result.suggested_response or ""
        for word in text.split(" "):
            if word:
                yield _sse("token", {"text": word + " "})
        yield _sse("done", json.loads(result.model_dump_json()))

    return StreamingResponse(events(), media_type="text/event-stream")


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\n" f"data: {json.dumps(data)}\n\n"
