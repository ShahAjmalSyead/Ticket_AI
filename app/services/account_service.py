from app.core.exceptions import (
    AccountChangeRefusedError,
    AgentNotAvailableError,
    EmailAlreadyRegisteredError,
    UserNotFoundError,
)
from app.core.security import hash_password
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.services.ticket_service import TicketService


def can_manage(admin: User, user: User) -> bool:
    """Whether an admin may change another person's account. The pages use it to choose which buttons to show."""
    return not user.is_service and user.id != admin.id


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

    def update(self, user_id: int, admin: User, changes: dict) -> User:
        """changes can hold full_name, email, password, role and is_active. Fields that are missing stay the same.

        Admins may change their own name, email and password, but not their own role or access. So the
        last working admin can never be locked out by accident.
        """
        user = self._get(user_id)
        new_role = changes.get("role", user.role)
        active = changes.get("is_active", user.is_active)
        if user.id == admin.id and (new_role != user.role or active != user.is_active):
            raise AccountChangeRefusedError("You cannot change your own role or deactivate your own account")

        email = changes.get("email", user.email).strip().lower()
        if email != user.email and self.users.get_by_email(email) is not None:
            raise EmailAlreadyRegisteredError()

        was_working_agent = user.takes_tickets and user.is_active
        user.email = email
        user.full_name = changes.get("full_name", user.full_name)
        user.role = new_role
        user.is_active = active
        if "password" in changes:
            user.password_hash = hash_password(changes["password"])  # also ends the account's older sign-ins
        self.users.save(user)
        # Nobody could work on the tickets of an agent who left, so they go back to the unassigned list.
        if was_working_agent and not (user.takes_tickets and user.is_active):
            self.tickets.release_active_tickets(user.id, admin)
        return user

    def delete(self, user_id: int, admin: User) -> None:
        """Delete an account for good. Its tickets and messages stay, because they are the support history."""
        user = self._get(user_id)
        if user.id == admin.id:
            raise AccountChangeRefusedError("You cannot delete your own account")
        if user.takes_tickets:
            self.tickets.release_active_tickets(user.id, admin)
        self.users.delete(user)

    def _get(self, user_id: int) -> User:
        user = self.users.get_by_id(user_id)
        if user is None:
            raise UserNotFoundError(user_id)
        if user.is_service:
            raise AccountChangeRefusedError("This account is used by the MCP tool server and cannot be changed here")
        return user
