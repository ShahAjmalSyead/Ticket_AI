"""The conversation and history of a ticket, for its customer, its agent and admins."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.access import get_current_user, require_ticket_access
from app.core.database import get_db
from app.models.activity import CUSTOMER_EVENTS, TicketMessage
from app.models.ticket import Ticket, TicketStatus
from app.models.user import User
from app.repositories.activity_repository import ActivityRepository
from app.schemas.dashboard import CustomerEventResponse, EventResponse, MessageCreate, MessageResponse

router = APIRouter(prefix="/api/tickets/{ticket_id}", tags=["ticket conversation"])


@router.get("/messages", response_model=list[MessageResponse])
def list_messages(ticket: Ticket = Depends(require_ticket_access), db: Session = Depends(get_db)):
    """Messages between the customer and support, oldest first."""
    return ActivityRepository(db).messages(ticket.id)


@router.post("/messages", response_model=MessageResponse, status_code=status.HTTP_201_CREATED)
def send_message(
    data: MessageCreate,
    user: User = Depends(get_current_user),
    ticket: Ticket = Depends(require_ticket_access),
    db: Session = Depends(get_db),
):
    """Write in the conversation. The other side sees it at once on the ticket. No email is sent."""
    if user.is_service:
        raise HTTPException(status_code=403, detail="Only a person can write to a customer")
    if ticket.status == TicketStatus.CLOSED:
        raise HTTPException(status_code=409, detail="This ticket is closed")
    return ActivityRepository(db).add_message(
        TicketMessage(
            ticket_id=ticket.id,
            from_staff=user.is_staff,
            author_id=user.id,
            author_name=user.full_name,
            body=data.body,
        )
    )


@router.get("/timeline")
def ticket_timeline(
    user: User = Depends(get_current_user),
    ticket: Ticket = Depends(require_ticket_access),
    db: Session = Depends(get_db),
) -> list[EventResponse | CustomerEventResponse]:
    """What changed on the ticket and when. Customers see only its creation and status changes."""
    activity = ActivityRepository(db)
    if user.is_staff:
        return [EventResponse.model_validate(e) for e in activity.events(ticket.id)]
    return [CustomerEventResponse.model_validate(e) for e in activity.events(ticket.id, CUSTOMER_EVENTS)]
