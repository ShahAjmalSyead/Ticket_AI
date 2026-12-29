from app.core.exceptions import (
    ReplyNotApprovableError,
    ReplyNotFoundError,
    ReplyNotPendingError,
    TicketClosedError,
    TicketNotFoundError,
)
from app.models.activity import TicketMessage
from app.models.reply import ReplyDraft
from app.models.ticket import TicketStatus
from app.models.user import User
from app.repositories.reply_repository import ReplyRepository
from app.repositories.ticket_repository import TicketRepository
from app.schemas.assist import AssistResponse
from app.services.analysis_service import AI_REASON, CRITICAL_REASON
from app.services.grounded_assist_service import NO_EVIDENCE_REPLY


class ReplyReviewService:
    """Keeps every AI draft until a support agent approves or rejects it. Only approved text reaches a customer."""

    def __init__(self, replies: ReplyRepository, tickets: TicketRepository):
        self.replies = replies
        self.tickets = tickets

    def save_draft(self, ticket_id: int, result: AssistResponse) -> AssistResponse:
        """Store the draft as pending and return it with its reply_id.

        A critical, uncertain or unsupported case is also escalated, so a person sees it.
        """
        ticket = self.tickets.get_by_id(ticket_id)
        if result.escalation_recommended and ticket is not None:
            default = CRITICAL_REASON if result.priority == "Critical" else AI_REASON
            ticket.escalate(" ".join(result.review_reasons) or default)  # saved together with the draft
        reply = self.replies.add_pending(ticket_id, result.model_dump(mode="json"))
        return result.model_copy(update={"reply_id": reply.id})

    def list(self, ticket_id: int) -> list[ReplyDraft]:
        if self.tickets.get_by_id(ticket_id) is None:
            raise TicketNotFoundError(ticket_id)
        return self.replies.list_for_ticket(ticket_id)

    def approve(
        self, ticket_id: int, reply_id: int, agent_name: str, final_response: str, sender: User | None = None
    ) -> ReplyDraft:
        """Record the approved text. With a sender, the customer also gets it, as a message from that person."""
        # This text is a note to the agent, not an answer for the customer.
        if final_response == NO_EVIDENCE_REPLY:
            raise ReplyNotApprovableError(
                "The knowledge base had no confident answer. Write a reply before approving."
            )
        message = None
        if sender is not None:
            ticket = self.tickets.get_by_id(ticket_id)
            if ticket is not None and ticket.status == TicketStatus.CLOSED:
                raise TicketClosedError()
            message = TicketMessage(
                ticket_id=ticket_id,
                from_staff=True,
                author_id=sender.id,
                author_name=sender.full_name,
                body=final_response,
            )
        return self._review(
            ticket_id,
            reply_id,
            message=message,
            status="approved",
            reviewed_by=agent_name,
            final_response=final_response,
        )

    def reject(self, ticket_id: int, reply_id: int, agent_name: str, note: str | None) -> ReplyDraft:
        return self._review(
            ticket_id, reply_id, status="rejected", reviewed_by=agent_name, review_note=note or None
        )

    def _review(self, ticket_id: int, reply_id: int, **changes) -> ReplyDraft:
        reply = self.replies.get(ticket_id, reply_id)
        if reply is None:
            raise ReplyNotFoundError(reply_id)
        if not self.replies.review(reply, **changes):
            raise ReplyNotPendingError(reply_id, reply.status)
        return reply
