"""Who is calling, and what they may do. Add these to a route to check the caller's sign-in and role."""

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import TicketNotFoundError
from app.models.ticket import Ticket
from app.models.user import Role, User
from app.repositories.ticket_repository import TicketRepository
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from app.services.ticket_service import TicketService

_bearer = HTTPBearer(auto_error=False)


def get_auth_service(db: Session = Depends(get_db)) -> AuthService:
    return AuthService(UserRepository(db), settings.secret_key, settings.access_token_hours)


def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Depends(_bearer),
    service: AuthService = Depends(get_auth_service),
) -> User:
    """The signed-in user. Missing, wrong or expired sign-in is refused with 401."""
    user = service.user_from_token(credentials.credentials) if credentials else None
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Sign in to continue",
            headers={"WWW-Authenticate": "Bearer"},
        )
    return user


def require_staff(user: User = Depends(get_current_user)) -> User:
    """Support agents and admins."""
    if not user.is_staff:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only support staff can do this")
    return user


def require_admin(user: User = Depends(get_current_user)) -> User:
    """Admins only. Used for accounts, assigning tickets, AI provider keys, prices and usage reports."""
    if user.role != Role.ADMIN:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only administrators can do this")
    return user


def require_agent(user: User = Depends(get_current_user)) -> User:
    """Support agents only, for actions on their own assigned tickets."""
    if not user.takes_tickets:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only support agents can do this")
    return user


def require_ticket_access(
    ticket_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
) -> Ticket:
    """The ticket in the address, if this user may open it (see can_access). Otherwise 404."""
    try:
        return TicketService(TicketRepository(db)).get_for(user, ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


def require_staff_ticket(
    _staff: User = Depends(require_staff), ticket: Ticket = Depends(require_ticket_access)
) -> Ticket:
    """The same, for staff work: admins on any ticket, agents on tickets assigned to them."""
    return ticket
