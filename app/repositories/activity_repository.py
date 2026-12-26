from sqlalchemy.orm import Session

from app.models.activity import TicketEvent, TicketMessage


class ActivityRepository:
    """Reads and writes ticket messages, and reads the ticket history."""

    def __init__(self, db: Session):
        self.db = db

    def add_message(self, message: TicketMessage) -> TicketMessage:
        self.db.add(message)
        self.db.commit()
        self.db.refresh(message)
        return message

    def messages(self, ticket_id: int) -> list[TicketMessage]:
        return self.db.query(TicketMessage).filter_by(ticket_id=ticket_id).order_by(TicketMessage.id).all()

    def events(self, ticket_id: int, kinds: tuple[str, ...] | None = None) -> list[TicketEvent]:
        query = self.db.query(TicketEvent).filter_by(ticket_id=ticket_id)
        if kinds is not None:
            query = query.filter(TicketEvent.kind.in_(kinds))
        return query.order_by(TicketEvent.id).all()

    def recent_events(self, limit: int) -> list[TicketEvent]:
        """The newest events on any ticket."""
        return self.db.query(TicketEvent).order_by(TicketEvent.id.desc()).limit(limit).all()
