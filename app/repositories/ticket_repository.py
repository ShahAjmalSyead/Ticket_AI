from sqlalchemy.orm import Session

from app.models.note import TicketNote
from app.models.reply import ReplyDraft
from app.models.ticket import Ticket


class TicketRepository:
    """The only class that reads and writes the tickets table."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, ticket: Ticket) -> Ticket:
        self.db.add(ticket)
        self.db.commit()
        self.db.refresh(ticket)
        return ticket

    def get_all(self, escalated: bool | None = None, owner_id: int | None = None) -> list[Ticket]:
        query = self.db.query(Ticket)
        if owner_id is not None:
            query = query.filter(Ticket.owner_id == owner_id)
        if escalated is not None:
            query = query.filter(Ticket.escalated_at.is_not(None) if escalated else Ticket.escalated_at.is_(None))
        return query.order_by(Ticket.id).all()

    def get_by_id(self, ticket_id: int) -> Ticket | None:
        return self.db.get(Ticket, ticket_id)

    def save(self, ticket: Ticket) -> Ticket:
        self.db.commit()
        self.db.refresh(ticket)
        return ticket

    def delete(self, ticket: Ticket) -> None:
        self.db.query(ReplyDraft).filter_by(ticket_id=ticket.id).delete()
        self.db.query(TicketNote).filter_by(ticket_id=ticket.id).delete()
        self.db.delete(ticket)
        self.db.commit()
