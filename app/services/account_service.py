from app.core.exceptions import AccountChangeRefusedError, AgentNotAvailableError, UserNotFoundError
from app.models.user import Role, User
from app.repositories.user_repository import UserRepository
from app.services.ticket_service import TicketService


class AccountService:
    """What an admin may do with accounts. It never touches HTTP."""

    def __init__(self, users: UserRepository, tickets: TicketService):
        self.users = users
        self.tickets = tickets

    def assignable_agent(self, agent_id: int) -> User:
        agent = self.users.get_by_id(agent_id)
        if agent is None or not agent.is_active or not agent.takes_tickets:
            raise AgentNotAvailableError()
        return agent

    def update(self, user_id: int, admin: User, full_name: str | None, role: Role | None, active: bool | None) -> User:
        user = self.users.get_by_id(user_id)
        if user is None:
            raise UserNotFoundError(user_id)
        if user.is_service:
            raise AccountChangeRefusedError("This account is used by the MCP tool server and cannot be changed here")
        changes_access = (role is not None and role != user.role) or (active is not None and active != user.is_active)
        if user.id == admin.id and changes_access:
            # Also makes sure there is always at least one working admin account.
            raise AccountChangeRefusedError("You cannot change your own role or deactivate your own account")

        was_agent = user.takes_tickets and user.is_active
        if full_name is not None:
            user.full_name = full_name
        if role is not None:
            user.role = role
        if active is not None:
            user.is_active = active
        self.users.save(user)
        # Nobody could work on the tickets of an agent who left, so they go back to the unassigned list.
        if was_agent and not (user.takes_tickets and user.is_active):
            self.tickets.release_active_tickets(user.id, admin)
        return user
