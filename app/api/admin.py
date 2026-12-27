"""Admins only: the dashboard, assigning tickets, and managing accounts."""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.access import require_admin
from app.core.database import get_db
from app.core.exceptions import (
    AccountChangeRefusedError,
    AgentNotAvailableError,
    EmailAlreadyRegisteredError,
    TicketNotFoundError,
    UserNotFoundError,
)
from app.models.user import Role, User
from app.repositories.ticket_repository import TicketRepository
from app.repositories.user_repository import UserRepository
from app.schemas.dashboard import AccountResponse, AccountUpdate, TicketAssignment
from app.schemas.ticket import TicketResponse
from app.services.account_service import AccountService, can_manage
from app.services.dashboard_service import DashboardService
from app.services.ticket_service import TicketService

router = APIRouter(prefix="/api/admin", tags=["admin"], dependencies=[Depends(require_admin)])


def get_account_service(db: Session = Depends(get_db)) -> AccountService:
    return AccountService(UserRepository(db), TicketService(TicketRepository(db)))


@router.get("/dashboard")
def admin_dashboard(db: Session = Depends(get_db)):
    """Ticket statistics, each agent's workload, and the latest activity."""
    return DashboardService(db).admin()


@router.put("/tickets/{ticket_id}/assignment", response_model=TicketResponse)
def assign_ticket(
    ticket_id: int,
    data: TicketAssignment,
    admin: User = Depends(require_admin),
    service: AccountService = Depends(get_account_service),
):
    """Give a ticket to an active support agent, or send agent_id null to take it back."""
    try:
        agent = None if data.agent_id is None else service.assignable_agent(data.agent_id)
        return service.tickets.assign(ticket_id, agent, admin)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AgentNotAvailableError as exc:
        raise HTTPException(status_code=422, detail=str(exc))


@router.get("/users", response_model=list[AccountResponse])
def list_accounts(
    role: Role | None = None, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    """Every account, with its number of tickets. Passwords are never returned."""
    return [
        AccountResponse.model_validate(user).model_copy(
            update={"ticket_count": tickets, "can_manage": can_manage(admin, user)}
        )
        for user, tickets in UserRepository(db).list_with_ticket_counts(role)
    ]


@router.patch("/users/{user_id}", response_model=AccountResponse)
def update_account(
    user_id: int,
    data: AccountUpdate,
    admin: User = Depends(require_admin),
    service: AccountService = Depends(get_account_service),
):
    """Change the name, email, password, role or status of an account. Takes effect immediately.

    Admins may edit their own name, email and password, but not their own role or status.
    """
    try:
        return service.update(user_id, admin, data.model_dump(exclude_unset=True, exclude_none=True))
    except EmailAlreadyRegisteredError:
        raise HTTPException(status_code=409, detail="An account with this email already exists")
    except UserNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AccountChangeRefusedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.delete("/users/{user_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_account(
    user_id: int,
    admin: User = Depends(require_admin),
    service: AccountService = Depends(get_account_service),
):
    """Delete an account. Its tickets and messages are kept. An agent's unfinished tickets become unassigned."""
    try:
        service.delete(user_id, admin)
    except UserNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except AccountChangeRefusedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
