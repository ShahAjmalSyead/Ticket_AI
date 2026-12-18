from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AIProviderError, ProviderNotConfiguredError, TicketNotFoundError
from app.integrations.base import AIProvider
from app.integrations.factory import build_provider
from app.repositories.ticket_repository import TicketRepository
from app.schemas.ticket import TicketCreate, TicketResponse, TicketUpdate
from app.services.analysis_service import AnalysisService
from app.services.ticket_service import TicketService

router = APIRouter(prefix="/api/tickets", tags=["tickets"])


def get_ticket_service(db: Session = Depends(get_db)) -> TicketService:
    return TicketService(TicketRepository(db))


def get_ai_provider() -> AIProvider:
    """Builds the AI provider chosen in the config. Tests replace this with a fake one."""
    try:
        return build_provider(settings)
    except ProviderNotConfiguredError as exc:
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
):
    service = AnalysisService(TicketRepository(db), provider)
    try:
        return service.analyze_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AIProviderError as exc:
        raise HTTPException(status_code=502, detail=str(exc))
