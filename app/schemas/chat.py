from typing import Annotated, Literal

from pydantic import BaseModel, Field, StringConstraints

ChatText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


MAX_TURN_LENGTH = 4000


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    text: str = Field(min_length=1, max_length=MAX_TURN_LENGTH)


class ChatRequest(BaseModel):
    message: ChatText
    # The conversation so far, kept by the browser. The server does not store conversations.
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


class ChatProposal(BaseModel):
    """A change the assistant prepared. Nothing happens until the person confirms it on the page."""

    action: Literal["create_ticket", "send_message", "set_status", "add_note"]
    ticket_id: int | None = None
    subject: str | None = None
    text: str | None = None
    status: str | None = None


class ChatResponse(BaseModel):
    reply: str
    sources: list[str]  # titles of the documents that were read for this answer
    proposal: ChatProposal | None
