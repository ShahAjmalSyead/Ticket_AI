from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.access import get_current_user
from app.api.dependencies import enforce_rate_limit, get_cache_dependency, get_embedder
from app.api.tickets import get_ai_provider
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider
from app.models.user import User
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.ticket_repository import TicketRepository
from app.repositories.trace_repository import TraceRepository
from app.schemas.chat import ChatRequest, ChatResponse
from app.services.cache import CacheBackend
from app.services.chat_service import ChatService
from app.services.embeddings import Embedder
from app.services.pricing import load_pricing
from app.services.retrieval import HybridRetriever
from app.services.ticket_service import TicketService

router = APIRouter(prefix="/api/chat", tags=["support chatbot"])


def get_chat_service(
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    cache: CacheBackend = Depends(get_cache_dependency),
    embedder: Embedder = Depends(get_embedder),
) -> ChatService:
    return ChatService(
        provider,
        TicketService(TicketRepository(db)),
        HybridRetriever(KnowledgeRepository(db), embedder, cache, cache_ttl_seconds=settings.cache_ttl_seconds),
        TraceRepository(db),
        load_pricing(db, settings.llm_pricing_json),
    )


@router.post("", response_model=ChatResponse, dependencies=[Depends(enforce_rate_limit)])
def chat(
    body: ChatRequest, user: User = Depends(get_current_user), service: ChatService = Depends(get_chat_service)
):
    """Ask the support assistant. It sees only what the signed-in person may open, and changes nothing.

    If the answer has a proposal, the page shows it with a Confirm button and then calls the normal endpoint.
    """
    if user.is_service:
        raise HTTPException(status_code=403, detail="Only a person can use the chat")
    try:
        return service.answer(user, body.message, body.history)
    except AIProviderError as exc:
        # The reason is about the AI account, so only staff get it.
        detail = str(exc) if user.is_staff else "The assistant is not available right now. Please create a ticket."
        raise HTTPException(status_code=502, detail=detail)
