from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.schemas.assist import AssistResponse

AgentName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
ReplyText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=10_000)]
ReviewNote = Annotated[str, StringConstraints(strip_whitespace=True, max_length=1000)]


class ReplyApproval(BaseModel):
    """The agent sends the exact text they approve, edited or not."""

    agent_name: AgentName
    final_response: ReplyText
    # Also put the text in the conversation on the ticket, where the customer reads it.
    send_to_customer: bool = False


class ReplyRejection(BaseModel):
    agent_name: AgentName
    note: ReviewNote | None = None


class ReplyDraftResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    status: Literal["pending", "approved", "rejected", "superseded"]
    draft: AssistResponse
    final_response: str | None
    reviewed_by: str | None
    review_note: str | None
    created_at: datetime
    reviewed_at: datetime | None
    sent_at: datetime | None
