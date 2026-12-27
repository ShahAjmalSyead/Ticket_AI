from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints

from app.models.user import Role

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
MessageText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=5000)]


class TicketAssignment(BaseModel):
    """agent_id must be sent. null takes the ticket back from its agent."""

    agent_id: int | None


class AccountUpdate(BaseModel):
    """Every field is optional. Only the fields you send are changed."""

    full_name: Name | None = None
    email: EmailStr | None = None
    password: str | None = Field(default=None, min_length=8, max_length=128)
    role: Role | None = None
    is_active: bool | None = None


class AccountResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    role: Role
    is_active: bool
    is_service: bool
    created_at: datetime
    # Tickets opened by a customer, or assigned to an agent. Only filled in by the account list.
    ticket_count: int | None = None
    # Whether the admin who asked may edit, deactivate and delete this account.
    can_manage: bool = False


class MessageCreate(BaseModel):
    body: MessageText


class MessageResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    from_staff: bool
    author_name: str
    body: str
    created_at: datetime


class EventResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    kind: str
    detail: str
    actor_name: str | None
    created_at: datetime


class CustomerEventResponse(BaseModel):
    """History as the customer sees it: what changed, but not which staff member did it."""

    model_config = ConfigDict(from_attributes=True)

    kind: str
    detail: str
    created_at: datetime
