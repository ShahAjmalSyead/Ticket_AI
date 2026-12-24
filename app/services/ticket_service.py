from app.core.exceptions import TicketNotFoundError
from app.models.ticket import Ticket
from app.repositories.ticket_repository import TicketRepository
from app.schemas.ticket import TicketCreate, TicketUpdate


class TicketService:
    """Business rules for tickets. It calls the repository and never touches HTTP."""

    def __init__(self, repo: TicketRepository):
        self.repo = repo

    def create_ticket(self, data: TicketCreate, owner_id: int | None = None) -> Ticket:
        return self.repo.add(Ticket(**data.model_dump(), owner_id=owner_id))

    def list_tickets(self, escalated: bool | None = None, owner_id: int | None = None) -> list[Ticket]:
        """Every ticket, or only the ones owned by owner_id (for customers)."""
        return self.repo.get_all(escalated, owner_id)

    def get_ticket(self, ticket_id: int, owner_id: int | None = None) -> Ticket:
        """A ticket by ID. With owner_id, a ticket owned by someone else counts as not found,
        so a customer cannot learn which ticket IDs exist."""
        ticket = self.repo.get_by_id(ticket_id)
        if ticket is None or (owner_id is not None and ticket.owner_id != owner_id):
            raise TicketNotFoundError(ticket_id)
        return ticket

    def update_ticket(self, ticket_id: int, data: TicketUpdate) -> Ticket:
        ticket = self.get_ticket(ticket_id)
        # Only change the fields that were sent and are not null.
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        for field, value in changes.items():
            setattr(ticket, field, value)
        return self.repo.save(ticket)

    def escalate(self, ticket_id: int, reason: str) -> Ticket:
        ticket = self.get_ticket(ticket_id)
        ticket.escalate(reason)
        return self.repo.save(ticket)

    def resolve_escalation(self, ticket_id: int) -> Ticket:
        ticket = self.get_ticket(ticket_id)
        ticket.escalated_at = ticket.escalation_reason = None
        return self.repo.save(ticket)

    def delete_ticket(self, ticket_id: int) -> None:
        ticket = self.get_ticket(ticket_id)
        self.repo.delete(ticket)
