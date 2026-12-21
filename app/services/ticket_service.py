from app.core.exceptions import TicketNotFoundError
from app.models.ticket import Ticket
from app.repositories.ticket_repository import TicketRepository
from app.schemas.ticket import TicketCreate, TicketUpdate


class TicketService:
    """Business rules for tickets. It calls the repository and never touches HTTP."""

    def __init__(self, repo: TicketRepository):
        self.repo = repo

    def create_ticket(self, data: TicketCreate) -> Ticket:
        return self.repo.add(Ticket(**data.model_dump()))

    def list_tickets(self, escalated: bool | None = None) -> list[Ticket]:
        return self.repo.get_all(escalated)

    def get_ticket(self, ticket_id: int) -> Ticket:
        ticket = self.repo.get_by_id(ticket_id)
        if ticket is None:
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
