from datetime import datetime, timezone

from sqlalchemy.orm import Session

from app.models.activity import TicketMessage
from app.models.reply import ReplyDraft


class ReplyRepository:
    """Reads and writes AI reply drafts and their reviews."""

    def __init__(self, db: Session):
        self.db = db

    def add_pending(self, ticket_id: int, draft: dict) -> ReplyDraft:
        """Save a new draft. Older unreviewed drafts for the ticket are marked superseded."""
        self.db.query(ReplyDraft).filter_by(ticket_id=ticket_id, status="pending").update(
            {"status": "superseded"}
        )
        reply = ReplyDraft(ticket_id=ticket_id, draft=draft)
        self.db.add(reply)
        self.db.commit()
        self.db.refresh(reply)
        return reply

    def get(self, ticket_id: int, reply_id: int) -> ReplyDraft | None:
        return self.db.query(ReplyDraft).filter_by(id=reply_id, ticket_id=ticket_id).first()

    def list_for_ticket(self, ticket_id: int) -> list[ReplyDraft]:
        """Newest first."""
        return (
            self.db.query(ReplyDraft)
            .filter_by(ticket_id=ticket_id)
            .order_by(ReplyDraft.id.desc())
            .all()
        )

    def review(self, reply: ReplyDraft, message: TicketMessage | None = None, **changes) -> bool:
        """Record a decision, only if the draft is still pending.

        The check and the change are one UPDATE, so two agents cannot both review a draft.
        The message to the customer, if any, is saved together with it: both happen or neither does.
        """
        now = datetime.now(timezone.utc)
        updated = (
            self.db.query(ReplyDraft)
            .filter_by(id=reply.id, status="pending")
            .update({**changes, "reviewed_at": now, "sent_at": now if message else None})
        )
        if updated and message is not None:
            self.db.add(message)
        self.db.commit()
        self.db.refresh(reply)
        return updated == 1
