from sqlalchemy.orm import Session

from app.models.note import TicketNote


class NoteRepository:
    """The only class that reads and writes the ticket_notes table."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, note: TicketNote) -> TicketNote:
        self.db.add(note)
        self.db.commit()
        self.db.refresh(note)
        return note

    def for_ticket(self, ticket_id: int) -> list[TicketNote]:
        return self.db.query(TicketNote).filter_by(ticket_id=ticket_id).order_by(TicketNote.id).all()

    def by_key(self, key: str) -> TicketNote | None:
        return self.db.query(TicketNote).filter_by(idempotency_key=key).first()
