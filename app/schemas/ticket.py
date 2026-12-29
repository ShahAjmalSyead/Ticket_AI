from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.ticket import TicketStatus


class TicketCreate(BaseModel):
    customer_name: str = Field(min_length=1, max_length=100)
    customer_email: EmailStr
    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)


class CustomerTicketCreate(BaseModel):
    """What a customer sends. Their name and email come from their sign-in, never from the request."""

    subject: str = Field(min_length=1, max_length=200)
    description: str = Field(min_length=1)


class TicketUpdate(BaseModel):
    """Every field is optional. Only the fields you send are changed."""

    customer_name: str | None = Field(default=None, min_length=1, max_length=100)
    customer_email: EmailStr | None = None
    subject: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, min_length=1)
    status: TicketStatus | None = None


class TicketEscalation(BaseModel):
    reason: str = Field(min_length=1, max_length=500)


class CustomerTicketResponse(BaseModel):
    """What a customer may see of their own ticket. AI analysis and escalation stay internal."""

    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_name: str
    customer_email: str
    subject: str
    description: str
    status: TicketStatus
    created_at: datetime
    updated_at: datetime


class TicketResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    customer_name: str
    customer_email: str
    subject: str
    description: str
    status: TicketStatus
    category: str | None
    priority: str | None
    sentiment: str | None
    summary: str | None
    requires_escalation: bool | None
    suggested_response: str | None  # not checked against the knowledge base: see /assist for that
    escalated_at: datetime | None
    escalation_reason: str | None
    assigned_to_id: int | None
    assigned_to_name: str | None
    assigned_at: datetime | None
    accepted_at: datetime | None
    resolved_at: datetime | None
    created_at: datetime
    updated_at: datetime
