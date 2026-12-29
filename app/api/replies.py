from fastapi import APIRouter, Depends, HTTPException

from app.api.access import get_current_user, require_staff_ticket
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.core.exceptions import (
    ReplyNotApprovableError,
    ReplyNotFoundError,
    ReplyNotPendingError,
    TicketClosedError,
    TicketNotFoundError,
)
from app.models.user import User
from app.repositories.reply_repository import ReplyRepository
from app.repositories.ticket_repository import TicketRepository
from app.schemas.reply import ReplyApproval, ReplyDraftResponse, ReplyRejection
from app.services.reply_review_service import ReplyReviewService

router = APIRouter(
    prefix="/api/tickets/{ticket_id}/replies", tags=["reply review"], dependencies=[Depends(require_staff_ticket)]
)


def get_reply_review_service(db: Session = Depends(get_db)) -> ReplyReviewService:
    return ReplyReviewService(ReplyRepository(db), TicketRepository(db))


@router.get("", response_model=list[ReplyDraftResponse])
def list_replies(ticket_id: int, service: ReplyReviewService = Depends(get_reply_review_service)):
    """Every AI draft for the ticket and its review, newest first."""
    try:
        return service.list(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{reply_id}/approve", response_model=ReplyDraftResponse)
def approve_reply(
    ticket_id: int,
    reply_id: int,
    body: ReplyApproval,
    user: User = Depends(get_current_user),
    service: ReplyReviewService = Depends(get_reply_review_service),
):
    """Record the text a support agent approved. With send_to_customer it also goes to the customer, on the ticket."""
    if body.send_to_customer and user.is_service:
        raise HTTPException(status_code=403, detail="Only a person can write to a customer")
    sender = user if body.send_to_customer else None
    try:
        return service.approve(ticket_id, reply_id, body.agent_name, body.final_response, sender)
    except TicketClosedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ReplyNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ReplyNotPendingError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
    except ReplyNotApprovableError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.post("/{reply_id}/reject", response_model=ReplyDraftResponse)
def reject_reply(
    ticket_id: int,
    reply_id: int,
    body: ReplyRejection,
    service: ReplyReviewService = Depends(get_reply_review_service),
):
    """Record that a support agent rejected the draft."""
    try:
        return service.reject(ticket_id, reply_id, body.agent_name, body.note)
    except ReplyNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except ReplyNotPendingError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
