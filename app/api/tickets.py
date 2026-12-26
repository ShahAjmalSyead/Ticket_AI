import json
import logging
from collections.abc import Generator

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.access import get_current_user, require_admin, require_staff_ticket, require_ticket_access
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
from app.models.ticket import Ticket
from app.models.user import User
from app.integrations.factory import build_provider, wrap_with_resilience
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.llm_config_repository import LLMConfigRepository
from app.repositories.ticket_repository import TicketRepository
from app.repositories.trace_repository import TraceRepository
from app.schemas.assist import AssistRequest, AssistResponse
from app.schemas.ticket import (
    CustomerTicketCreate,
    CustomerTicketResponse,
    TicketCreate,
    TicketEscalation,
    TicketResponse,
    TicketUpdate,
)
from app.services.analysis_service import AnalysisService
from app.services.cache import CacheBackend
from app.services.embeddings import Embedder
from app.services.grounded_assist_service import GroundedAssistService
from app.services.llm_config_service import LLMConfigService
from app.services.pricing import load_pricing
from app.services.reply_review_service import ReplyReviewService
from app.services.retrieval import HybridRetriever
from app.services.ticket_service import TicketService

logger = logging.getLogger(__name__)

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
        saved = service.get_fallback()
        fallback = service.build(saved, settings.llm_timeout_seconds) if saved else None
        return wrap_with_resilience(primary, settings, fallback)
    except (ProviderNotConfiguredError, LLMConfigInvalidError, EncryptionError) as exc:
        raise HTTPException(status_code=502, detail=str(exc))


def _view(user: User, ticket) -> TicketResponse | CustomerTicketResponse:
    """Staff see the full ticket. Customers see only the parts meant for them."""
    if user.is_staff:
        return TicketResponse.model_validate(ticket)
    return CustomerTicketResponse.model_validate(ticket)


@router.post("", status_code=status.HTTP_201_CREATED)
def create_ticket(
    data: TicketCreate | CustomerTicketCreate,
    user: User = Depends(get_current_user),
    service: TicketService = Depends(get_ticket_service),
):
    """Open a ticket.

    A customer's ticket always uses the name and email of their own account, whatever the request
    contains, and is linked to their user ID. Staff must give the customer's name and email.
    A ticket recorded by a support agent is assigned to that agent.
    """
    if not user.is_staff:
        account_data = TicketCreate(
            customer_name=user.full_name,
            customer_email=user.email,
            subject=data.subject,
            description=data.description,
        )
        return _view(user, service.create_ticket(account_data, owner_id=user.id, actor=user))
    if not isinstance(data, TicketCreate):
        raise HTTPException(
            status_code=422,
            detail="Staff must give the customer's name and email",
        )
    return _view(user, service.create_ticket(data, actor=user))


@router.get("")
def list_tickets(
    escalated: bool | None = None,
    user: User = Depends(get_current_user),
    service: TicketService = Depends(get_ticket_service),
):
    """Admins: every ticket. Agents: those assigned to them. Customers: only their own.

    escalated=true lists only those waiting for a person.
    """
    return [_view(user, t) for t in service.list_for(user, escalated)]


@router.get("/{ticket_id}")
def get_ticket(user: User = Depends(get_current_user), ticket: Ticket = Depends(require_ticket_access)):
    return _view(user, ticket)


@router.patch("/{ticket_id}", response_model=TicketResponse, dependencies=[Depends(require_staff_ticket)])
def update_ticket(
    ticket_id: int,
    data: TicketUpdate,
    user: User = Depends(get_current_user),
    service: TicketService = Depends(get_ticket_service),
):
    try:
        return service.update_ticket(ticket_id, data, user)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/{ticket_id}", status_code=status.HTTP_204_NO_CONTENT, dependencies=[Depends(require_admin)])
def delete_ticket(ticket_id: int, service: TicketService = Depends(get_ticket_service)):
    """Admins only. Its messages, notes, replies and history are deleted too."""
    try:
        service.delete_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{ticket_id}/escalation", response_model=TicketResponse, dependencies=[Depends(require_staff_ticket)])
def escalate_ticket(
    ticket_id: int, data: TicketEscalation, service: TicketService = Depends(get_ticket_service)
):
    """Hand the ticket to a person. The AI does this too, for critical, uncertain or unsupported cases."""
    try:
        return service.escalate(ticket_id, data.reason)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.delete("/{ticket_id}/escalation", response_model=TicketResponse, dependencies=[Depends(require_staff_ticket)])
def resolve_escalation(ticket_id: int, service: TicketService = Depends(get_ticket_service)):
    """Record that a person has handled the ticket."""
    try:
        return service.resolve_escalation(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post(
    "/{ticket_id}/analyze",
    response_model=TicketResponse,
    dependencies=[Depends(require_staff_ticket), Depends(enforce_rate_limit)],
)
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
        pricing=load_pricing(db, settings.llm_pricing_json),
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
        pricing=load_pricing(db, settings.llm_pricing_json),
    )


def _load_ticket_or_404(db: Session, ticket_id: int):
    ticket = TicketRepository(db).get_by_id(ticket_id)
    if ticket is None:
        raise HTTPException(status_code=404, detail=f"Ticket {ticket_id} not found")
    return ticket


@router.post(
    "/{ticket_id}/assist",
    response_model=AssistResponse,
    dependencies=[Depends(require_staff_ticket), Depends(enforce_rate_limit)],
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
    dependencies=[Depends(require_staff_ticket), Depends(enforce_rate_limit)],
)
def assist_ticket_stream(
    ticket_id: int,
    body: AssistRequest | None = None,
    db: Session = Depends(get_db),
    service: GroundedAssistService = Depends(get_grounded_assist),
    reviews: ReplyReviewService = Depends(get_reply_review_service),
):
    """The same as /assist, sent as server-sent events.

    Events: progress (each step as it starts), status, token (the reply, word by word), done (the full
    result), or error. The reply is checked completely before any text is sent, so only a verified
    reply is streamed. Unverified replies are not streamed as answers.
    """
    ticket = _load_ticket_or_404(db, ticket_id)
    options = body or AssistRequest()

    def events():
        # The 200 status is already sent by now, so a failure has to be reported as an event.
        try:
            yield from draft()
        except Exception as exc:
            logger.error("Streamed reply failed: %s", type(exc).__name__)
            yield _sse("error", {"detail": "The reply could not be created. Please try again."})

    def draft() -> Generator[str, None, None]:
        steps = service.assist_steps(
            ticket.id,
            ticket.subject,
            ticket.description,
            category=options.category,
            document_type=options.document_type,
        )
        while True:
            try:
                yield _sse("progress", {"step": next(steps)})
            except StopIteration as finished:
                result = finished.value
                break
        result = reviews.save_draft(ticket_id, result)
        yield _sse("status", {"status": result.status, "citations": len(result.citations)})
        text = result.suggested_response or ""
        for word in text.split(" "):
            if word:
                yield _sse("token", {"text": word + " "})
        yield _sse("done", json.loads(result.model_dump_json()))

    # Without these headers a proxy can hold events back until the reply is complete.
    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)


def _sse(event: str, data: dict) -> str:
    return f"event: {event}\n" f"data: {json.dumps(data)}\n\n"
