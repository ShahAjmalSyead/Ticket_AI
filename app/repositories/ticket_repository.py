from sqlalchemy.orm import Session

from app.models.activity import TicketEvent, TicketMessage
from app.models.note import TicketNote
from app.models.reply import ReplyDraft
from app.models.ticket import Ticket
from app.models.user import User


class TicketRepository:
    """The only class that reads and writes the tickets table."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, ticket: Ticket, actor: User | None = None) -> Ticket:
        self.db.add(ticket)
        self.db.flush()  # gives the ticket its ID, which the history entry needs
        self.record(ticket, "created", "Ticket created", actor)
        return self.save(ticket)

    def get_all(
        self,
        escalated: bool | None = None,
        owner_id: int | None = None,
        assigned_to_id: int | None = None,
    ) -> list[Ticket]:
        query = self.db.query(Ticket)
        if owner_id is not None:
            query = query.filter(Ticket.owner_id == owner_id)
        if assigned_to_id is not None:
            query = query.filter(Ticket.assigned_to_id == assigned_to_id)
        if escalated is not None:
            query = query.filter(Ticket.escalated_at.is_not(None) if escalated else Ticket.escalated_at.is_(None))
        return query.order_by(Ticket.id).all()

    def get_by_id(self, ticket_id: int) -> Ticket | None:
        return self.db.get(Ticket, ticket_id)

    def record(self, ticket: Ticket, kind: str, detail: str, actor: User | None) -> None:
        """Add a line to the ticket's history. It is saved together with the change it describes."""
        self.db.add(
            TicketEvent(
                ticket_id=ticket.id,
                kind=kind,
                detail=detail[:300],
                actor_id=actor.id if actor else None,
                actor_name=actor.full_name if actor else None,
            )
        )

    def save(self, ticket: Ticket) -> Ticket:
        self.db.commit()
        self.db.refresh(ticket)
        return ticket

    def delete(self, ticket: Ticket) -> None:
        for related in (ReplyDraft, TicketNote, TicketMessage, TicketEvent):
            self.db.query(related).filter_by(ticket_id=ticket.id).delete()
        self.db.delete(ticket)
        self.db.commit()
