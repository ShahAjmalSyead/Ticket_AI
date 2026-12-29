from sqlalchemy.exc import IntegrityError

from app.core.exceptions import TicketNotFoundError
from app.models.note import TicketNote
from app.repositories.note_repository import NoteRepository
from app.repositories.ticket_repository import TicketRepository


class NoteService:
    """Internal notes on tickets. Repeating a write with the same idempotency key adds nothing new."""

    def __init__(self, notes: NoteRepository, tickets: TicketRepository):
        self.notes = notes
        self.tickets = tickets

    def add(
        self,
        ticket_id: int,
        text: str,
        author_id: int | None,
        idempotency_key: str | None = None,
        run_id: str | None = None,
    ) -> TicketNote:
        if self.tickets.get_by_id(ticket_id) is None:
            raise TicketNotFoundError(ticket_id)
        if idempotency_key:
            existing = self.notes.by_key(idempotency_key)
            if existing is not None:
                return existing
        note = TicketNote(
            ticket_id=ticket_id,
            text=text,
            idempotency_key=idempotency_key,
            run_id=run_id,
            author_id=author_id,
        )
        try:
            return self.notes.add(note)
        except IntegrityError:
            # A repeated request added the same key a moment earlier. The database allows each key once.
            self.notes.db.rollback()
            existing = self.notes.by_key(idempotency_key) if idempotency_key else None
            if existing is None:
                raise
            return existing

    def for_ticket(self, ticket_id: int) -> list[TicketNote]:
        if self.tickets.get_by_id(ticket_id) is None:
            raise TicketNotFoundError(ticket_id)
        return self.notes.for_ticket(ticket_id)
