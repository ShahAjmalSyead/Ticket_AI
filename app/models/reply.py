from datetime import datetime, timezone

from sqlalchemy import JSON, DateTime, ForeignKey, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.database import Base


def _now() -> datetime:
    return datetime.now(timezone.utc)


class ReplyDraft(Base):
    """One AI draft for a ticket, and what the support agent decided about it.

    status: pending, approved, rejected, or superseded (a newer draft replaced it before review).
    Approving only records the decision. The system never sends anything to a customer.
    """

    __tablename__ = "reply_drafts"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    ticket_id: Mapped[int] = mapped_column(ForeignKey("tickets.id", ondelete="CASCADE"), index=True)
    status: Mapped[str] = mapped_column(String(20), default="pending")
    # The full structured AI result, exactly as the agent saw it. Never changed by a review.
    draft: Mapped[dict] = mapped_column(JSON)
    # The text the agent approved, which may differ from the AI draft.
    final_response: Mapped[str | None] = mapped_column(Text, nullable=True)
    # Typed in by the agent. The app has no login, so this name is not verified.
    reviewed_by: Mapped[str | None] = mapped_column(String(100), nullable=True)
    review_note: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=_now)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
