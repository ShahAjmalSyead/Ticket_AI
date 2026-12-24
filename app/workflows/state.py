"""The shared state that every agent reads and writes. Agents pass structured data through it, not chat text."""

import operator
from typing import Annotated, Literal, TypedDict

from pydantic import BaseModel, Field


class Evidence(BaseModel):
    """One knowledge-base passage the research agent found."""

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
    sources_used: list[int] = Field(default_factory=list)  # chunk IDs the answer relies on


class ProposedAction(BaseModel):
    """An operation the execution agent wants to perform. Every action waits for a person's decision."""

    action: Literal["add_internal_note", "set_status"]
    ticket_id: int
    value: str
    reason: str
    requires_approval: bool = True


class AgentEvent(TypedDict):
    agent: str
    event: str
    at: str  # ISO 8601 time
    detail: str


class WorkflowState(TypedDict, total=False):
    run_id: str
    ticket_id: int
    subject: str
    description: str
    research_rounds: int
    evidence: list[dict]  # Evidence, as plain dicts so the checkpoint can store them
    analysis: dict | None  # AgentAnalysis as a plain dict
    proposed_actions: list[dict]
    decision: dict | None  # {"decision": "approve" | "reject", "reviewer_id": int}
    applied: list[dict]  # {"index", "tool"} for each proposed action already done; stops repeats after a restart
    apply_error: str | None  # set when an approved action could not be done
    next_step: str
    stop_reason: str | None
    status: str  # running, awaiting_approval, completed, escalated, failed, rejected
    error: str | None
    events: Annotated[list[AgentEvent], operator.add]  # appended by every agent, never overwritten
