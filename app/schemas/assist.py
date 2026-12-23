from typing import Literal

from pydantic import BaseModel, Field

from app.integrations.base import TicketAnalysis

Confidence = Literal["low", "medium", "high"]
AssistStatus = Literal["answered", "needs_review", "insufficient_evidence"]


class GroundedDraft(TicketAnalysis):
    """What the model must return for a grounded answer. Every field is checked."""

    cited_sources: list[int] = Field(default_factory=list)
    evidence_sufficient: bool
    conflicting_information: bool
    confidence: Confidence


class AssistRequest(BaseModel):
    """Optional filters that limit which knowledge documents are searched."""

    category: Literal["Technical", "Billing", "Account", "General"] | None = None
    document_type: Literal["FAQ", "Troubleshooting", "Policy", "Product Doc", "Resolved Ticket"] | None = None


class Citation(BaseModel):
    source_number: int
    chunk_id: int
    document_id: int
    title: str
    filename: str
    excerpt: str
    relevance_score: float | None = None  # 0 to 1, as in search. None in drafts saved before it existed


class AssistResponse(BaseModel):
    """A suggested reply for one ticket. A support agent must approve it before anything is sent.

    status:
      answered              the reply is backed by cited sources and passed every check
      needs_review          a draft exists, but a check failed (conflict, no valid citation, low
                            confidence, or the model could not give a valid answer)
      insufficient_evidence the knowledge base does not contain an answer; no draft is offered
    """

    ticket_id: int | None
    status: AssistStatus
    suggested_response: str | None  # verified replies only
    unverified_draft: str | None  # shown only for needs_review, clearly marked as unchecked
    category: str | None
    priority: str | None
    sentiment: str | None
    summary: str | None
    escalation_recommended: bool
    review_reasons: list[str]
    confidence: str | None
    citations: list[Citation]
    sources_considered: list[Citation]
    retrieval: dict
    prompt_version: str
    provider: str | None
    model: str | None
    trace_id: int
    requires_agent_approval: bool = True
    reply_id: int | None = None  # the saved draft to approve or reject; None in evaluations
