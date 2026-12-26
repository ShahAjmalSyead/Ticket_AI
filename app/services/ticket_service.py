from datetime import datetime, timezone

from app.core.exceptions import TicketAlreadyAcceptedError, TicketNotFoundError
from app.models.ticket import FINISHED_STATUSES, Ticket, TicketStatus
from app.models.user import Role, User
from app.repositories.ticket_repository import TicketRepository
from app.schemas.ticket import TicketCreate, TicketUpdate


def can_access(user: User, ticket: Ticket) -> bool:
    """The one rule for who may open a ticket.

    Admins: every ticket. Agents: tickets assigned to them. Customers: tickets they opened.
    The MCP service account works for whichever person approved a change, so it can open any ticket.
    """
    if user.role == Role.ADMIN or user.is_service:
        return True
    if user.role == Role.SUPPORT_AGENT:
        return ticket.assigned_to_id == user.id
    return ticket.owner_id == user.id


class TicketService:
    """Business rules for tickets. It calls the repository and never touches HTTP."""

    def __init__(self, repo: TicketRepository):
        self.repo = repo

    def create_ticket(
        self, data: TicketCreate, owner_id: int | None = None, actor: User | None = None
    ) -> Ticket:
        ticket = Ticket(**data.model_dump(), owner_id=owner_id)
        # An agent who records a ticket for a customer keeps it. Otherwise they could not open it again.
        if actor is not None and actor.takes_tickets:
            ticket.assigned_to_id = actor.id
            ticket.assigned_at = ticket.accepted_at = datetime.now(timezone.utc)
        return self.repo.add(ticket, actor)

    def list_for(self, user: User, escalated: bool | None = None) -> list[Ticket]:
        """The tickets this user may open (the same rule as can_access)."""
        if user.role == Role.ADMIN or user.is_service:
            return self.repo.get_all(escalated)
        if user.role == Role.SUPPORT_AGENT:
            return self.repo.get_all(escalated, assigned_to_id=user.id)
        return self.repo.get_all(escalated, owner_id=user.id)

    def get_ticket(self, ticket_id: int) -> Ticket:
        ticket = self.repo.get_by_id(ticket_id)
        if ticket is None:
            raise TicketNotFoundError(ticket_id)
        return ticket

    def get_for(self, user: User, ticket_id: int) -> Ticket:
        """A ticket the user may open. Any other ticket counts as not found,
        so nobody can learn which ticket IDs exist."""
        ticket = self.get_ticket(ticket_id)
        if not can_access(user, ticket):
            raise TicketNotFoundError(ticket_id)
        return ticket

    def update_ticket(self, ticket_id: int, data: TicketUpdate, actor: User | None = None) -> Ticket:
        ticket = self.get_ticket(ticket_id)
        # Only change the fields that were sent and are not null.
        changes = data.model_dump(exclude_unset=True, exclude_none=True)
        status = changes.pop("status", None)
        for field, value in changes.items():
            setattr(ticket, field, value)
        if status is not None:
            self._set_status(ticket, status, actor)
        return self.repo.save(ticket)

    def _set_status(self, ticket: Ticket, status: TicketStatus, actor: User | None) -> None:
        if ticket.status == status:
            return
        self.repo.record(ticket, "status", f"{ticket.status.value} → {status.value}", actor)
        ticket.status = status
        if status not in FINISHED_STATUSES:
            ticket.resolved_at = None  # reopened
        elif ticket.resolved_at is None:
            ticket.resolved_at = datetime.now(timezone.utc)

    def assign(self, ticket_id: int, agent: User | None, actor: User | None) -> Ticket:
        """Give the ticket to an agent, or to nobody (None). A new agent has to accept it again."""
        ticket = self.get_ticket(ticket_id)
        if ticket.assigned_to_id == (agent.id if agent else None):
            return ticket
        if agent is None:
            self.repo.record(ticket, "unassigned", "No longer assigned to an agent", actor)
        else:
            self.repo.record(ticket, "assigned", f"Assigned to {agent.full_name}", actor)
        ticket.assigned_to_id = agent.id if agent else None
        ticket.assigned_at = datetime.now(timezone.utc) if agent else None
        ticket.accepted_at = None
        return self.repo.save(ticket)

    def release_active_tickets(self, agent_id: int, actor: User | None) -> None:
        """Take back an agent's unfinished tickets, so an admin can give them to someone else."""
        for ticket in self.repo.get_all(assigned_to_id=agent_id):
            if ticket.status not in FINISHED_STATUSES:
                self.assign(ticket.id, None, actor)

    def accept(self, ticket_id: int, agent: User) -> Ticket:
        """The assigned agent starts work. An open ticket moves to In Progress."""
        ticket = self.get_for(agent, ticket_id)
        if ticket.accepted_at is not None:
            raise TicketAlreadyAcceptedError(ticket_id)
        ticket.accepted_at = datetime.now(timezone.utc)
        self.repo.record(ticket, "accepted", "Accepted", agent)
        if ticket.status == TicketStatus.OPEN:
            self._set_status(ticket, TicketStatus.IN_PROGRESS, agent)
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
