"""Support agents only: their own dashboard, and accepting tickets assigned to them."""

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.access import require_agent
from app.core.database import get_db
from app.core.exceptions import TicketAlreadyAcceptedError, TicketNotFoundError
from app.models.user import User
from app.repositories.ticket_repository import TicketRepository
from app.schemas.ticket import TicketResponse
from app.services.dashboard_service import DashboardService
from app.services.ticket_service import TicketService

router = APIRouter(prefix="/api/agent", tags=["agent"])


@router.get("/dashboard")
def agent_dashboard(agent: User = Depends(require_agent), db: Session = Depends(get_db)):
    """The signed-in agent's own workload and performance. Their tickets come from GET /api/tickets."""
    return DashboardService(db).agent(agent)


@router.post("/tickets/{ticket_id}/accept", response_model=TicketResponse)
def accept_ticket(ticket_id: int, agent: User = Depends(require_agent), db: Session = Depends(get_db)):
    """Accept a ticket assigned to you. An open ticket moves to In Progress."""
    try:
        return TicketService(TicketRepository(db)).accept(ticket_id, agent)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except TicketAlreadyAcceptedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
