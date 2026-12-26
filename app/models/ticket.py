import enum
from datetime import datetime, timezone

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.models.user import User


class TicketStatus(str, enum.Enum):
    OPEN = "Open"
    IN_PROGRESS = "In Progress"
    UNDER_REVIEW = "Under Review"  # a person or agent workflow is checking the ticket
    NEEDS_INFORMATION = "Needs Information"  # waiting for the customer to reply
    RESOLVED = "Resolved"
    CLOSED = "Closed"


# No more work is expected on a ticket with one of these.
FINISHED_STATUSES = (TicketStatus.RESOLVED, TicketStatus.CLOSED)


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Ticket(Base):
    __tablename__ = "tickets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    customer_name: Mapped[str] = mapped_column(String(100))
    customer_email: Mapped[str] = mapped_column(String(255))
    subject: Mapped[str] = mapped_column(String(200))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[TicketStatus] = mapped_column(
        Enum(TicketStatus), default=TicketStatus.OPEN
    )

    # The customer account that opened the ticket. Customers can only see tickets with their own ID here.
    # Empty for tickets that staff entered on a customer's behalf.
    owner_id: Mapped[int | None] = mapped_column(Integer, nullable=True, index=True)

    # The support agent working on the ticket. Agents can only open tickets with their own ID here.
    assigned_to_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    assignee: Mapped[User | None] = relationship(User, lazy="joined", viewonly=True)
    assigned_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # When the ticket was resolved or closed. Empty again if it is reopened.
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    # Filled in by the AI analysis. Empty until /analyze is called.
    category: Mapped[str | None] = mapped_column(String(20), nullable=True)
    priority: Mapped[str | None] = mapped_column(String(20), nullable=True)
    sentiment: Mapped[str | None] = mapped_column(String(20), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    requires_escalation: Mapped[bool | None] = mapped_column(Boolean, nullable=True)
    suggested_response: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Set while the ticket waits for a person to take over. Cleared when someone has handled it.
    escalated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    escalation_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=_now, onupdate=_now
    )

    @property
    def assigned_to_name(self) -> str | None:
        return self.assignee.full_name if self.assignee else None

    def escalate(self, reason: str) -> None:
        """Hand the ticket to a person. A ticket that is already waiting keeps its first reason."""
        if self.escalated_at is None:
            self.escalated_at = _now()
            self.escalation_reason = reason[:500]
