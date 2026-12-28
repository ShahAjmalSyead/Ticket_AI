from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class WorkflowRun(Base):
    """One agent workflow run for a ticket. Its detailed steps live in the LangGraph checkpoints."""

    __tablename__ = "workflow_runs"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)
    ticket_id: Mapped[int] = mapped_column(Integer, index=True)
    status: Mapped[str] = mapped_column(String(30), default="running")
    stop_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now, onupdate=_now)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Set while a server is working on the run, and renewed after every step. Only one request can hold it,
    # so nothing is done twice. If the server stops, the time passes and the run can be continued.
    busy_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    # Log lines about the run itself (interrupted, continued). The agents' own lines are in the checkpoints.
    recovery_log: Mapped[list | None] = mapped_column(JSON, nullable=True)

    # Counts for the dashboard, copied from the run's log so it does not have to read every checkpoint.
    stats: Mapped[dict | None] = mapped_column(JSON, nullable=True)

    @property
    def is_busy(self) -> bool:
        if self.busy_until is None:
            return False
        until = self.busy_until
        if until.tzinfo is None:  # SQLite does not keep the time zone
            until = until.replace(tzinfo=timezone.utc)
        return until > _now()

    @property
    def current_status(self) -> str:
        """The saved status, except that a run nobody works on any more is "interrupted", not "running"."""
        return "interrupted" if self.status == "running" and not self.is_busy else self.status
