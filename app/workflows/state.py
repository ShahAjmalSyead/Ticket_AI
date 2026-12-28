"""The shared state that every agent reads and writes. Agents pass structured data through it, not chat text."""

import operator
from typing import Annotated, Literal, NotRequired, TypedDict

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    """One knowledge base passage or resolved ticket that the research agent found."""

    chunk_id: int
    filename: str
    title: str
    content: str
    score: float


class AgentAnalysis(BaseModel):
    """The analysis agent's structured answer. The workflow only acts on this, never on free text."""

    likely_cause: str = Field(min_length=1, max_length=1000)
    confidence: float = Field(ge=0, le=1)
    recommended_resolution: str = Field(min_length=1, max_length=2000)
    needs_customer_info: bool = False
    escalate: bool = False
    uncertainty: str = Field(default="", max_length=1000)
    # Other words to search for, when the passages do not answer the ticket. "" means no new search is needed.
    search_again_for: str = Field(default="", max_length=200)
    sources_used: list[int] = Field(default_factory=list)  # chunk IDs the answer relies on


class ProposedAction(BaseModel):
    """An operation the execution agent wants to perform. Every action waits for a person's decision."""

    action: Literal["add_internal_note", "set_status"]
    ticket_id: int
    value: str
    reason: str
    requires_approval: bool = True


class Review(TypedDict):
    """What a person decided about one version of the plan."""

    decision: Literal["approve", "reject", "request_changes"]
    note: str | None
    plan_version: int
    reviewer_id: int
    reviewer_name: str
    at: str  # ISO 8601 time


class AgentEvent(TypedDict):
    agent: str
    event: str
    at: str  # ISO 8601 time
    detail: str
    duration_ms: NotRequired[int]
    # Tool calls only: which proposed action it was for, and which try.
    action_index: NotRequired[int]
    attempt: NotRequired[int]


class WorkflowState(TypedDict, total=False):
    run_id: str
    ticket_id: int
    subject: str
    description: str
    ticket_summary: dict  # subject, category, priority and AI summary at the start, for the final report
    research_rounds: int
    evidence: list[dict]  # Evidence, as plain dicts so the checkpoint can store them
    analysis: dict | None  # AgentAnalysis as a plain dict
    proposed_actions: list[dict]
    decision: dict | None  # the latest Review of the current plan; empty again while a new plan is made
    approvals: Annotated[list[dict], operator.add]  # every Review, oldest first, never overwritten
    applied: list[dict]  # {"index", "tool"} for each proposed action already done; stops repeats after a restart
    apply_error: str | None  # set when an approved action could not be done
    next_step: str
    stop_reason: str | None
    status: str  # running, awaiting_approval, completed, escalated, failed, rejected
    error: str | None
    retryable: bool  # the failure may pass (AI or tool server unavailable), so the run can be continued
    events: Annotated[list[AgentEvent], operator.add]  # appended by every agent, never overwritten
