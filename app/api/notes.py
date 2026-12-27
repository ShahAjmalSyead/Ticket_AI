from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.access import require_staff, require_staff_ticket
from app.core.database import get_db
from app.core.exceptions import TicketNotFoundError
from app.models.user import User
from app.repositories.note_repository import NoteRepository
from app.repositories.ticket_repository import TicketRepository
from app.repositories.workflow_repository import WorkflowRunRepository
from app.schemas.note import NoteCreate, NoteResponse
from app.services.note_service import NoteService

router = APIRouter(
    prefix="/api/tickets/{ticket_id}", tags=["ticket notes"], dependencies=[Depends(require_staff_ticket)]
)


def get_note_service(db: Session = Depends(get_db)) -> NoteService:
    return NoteService(NoteRepository(db), TicketRepository(db))


@router.get("/notes", response_model=list[NoteResponse])
def list_notes(ticket_id: int, service: NoteService = Depends(get_note_service)):
    """Internal notes. Staff only; customers never see these."""
    try:
        return service.for_ticket(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/notes", response_model=NoteResponse, status_code=status.HTTP_201_CREATED)
def add_note(
    ticket_id: int,
    data: NoteCreate,
    user: User = Depends(require_staff),
    service: NoteService = Depends(get_note_service),
):
    try:
        return service.add(ticket_id, data.text, user.id, data.idempotency_key, data.run_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/history")
def ticket_history(ticket_id: int, db: Session = Depends(get_db)):
    """Everything the workflow and staff did on this ticket: its runs and its internal notes. Staff only."""
    if TicketRepository(db).get_by_id(ticket_id) is None:
        raise HTTPException(status_code=404, detail=str(TicketNotFoundError(ticket_id)))
    runs = WorkflowRunRepository(db).for_ticket(ticket_id)
    notes = NoteRepository(db).for_ticket(ticket_id)
    return {
        "ticket_id": ticket_id,
        "runs": [
            {
                "run_id": r.id,
                "status": r.current_status,
                "stop_reason": r.stop_reason,
                "started_at": r.created_at,
                "updated_at": r.updated_at,
                "finished_at": r.finished_at,
            }
            for r in runs
        ],
        "notes": [NoteResponse.model_validate(n).model_dump(mode="json") for n in notes],
    }
