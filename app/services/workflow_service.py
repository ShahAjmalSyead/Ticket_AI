"""Starts agent workflow runs, shows their progress, and resumes them after a person decides. No HTTP here."""

import uuid

from langgraph.types import Command
from sqlalchemy.orm import Session

from app.core.exceptions import (
    TicketNotFoundError,
    WorkflowNotAwaitingDecisionError,
    WorkflowRunNotFoundError,
)
from app.models.workflow import WorkflowRun
from app.repositories.ticket_repository import TicketRepository

AWAITING_APPROVAL = "awaiting_approval"
FINAL_STATUSES = ("completed", "rejected", "escalated", "failed")


def _pending_proposals(state) -> list[dict]:
    for task in state.tasks:
        for pause in task.interrupts:
            if isinstance(pause.value, dict) and "proposed_actions" in pause.value:
                return pause.value["proposed_actions"]
    return []


class WorkflowService:
    def __init__(self, graph, db: Session):
        self.graph = graph
        self.db = db
        self.tickets = TicketRepository(db)

    def start(self, ticket_id: int) -> dict:
        ticket = self.tickets.get_by_id(ticket_id)
        if ticket is None:
            raise TicketNotFoundError(ticket_id)

        run_id = uuid.uuid4().hex
        self._save_run(WorkflowRun(id=run_id, ticket_id=ticket_id, status="running"))
        config = {"configurable": {"thread_id": run_id}}
        self.graph.invoke(
            {
                "run_id": run_id,
                "ticket_id": ticket_id,
                "subject": ticket.subject,
                "description": ticket.description,
                "research_rounds": 0,
                "evidence": [],
                "analysis": None,
                "proposed_actions": [],
                "decision": None,
                "applied": [],
                "apply_error": None,
                "status": "running",
                "error": None,
                "events": [],
            },
            config,
        )
        return self.snapshot(run_id)

    def snapshot(self, run_id: str) -> dict:
        run = self._load_run(run_id)
        state = self.graph.get_state({"configurable": {"thread_id": run_id}})
        values = state.values

        # A run paused at the approval step has a next step, no decision yet and no final status.
        # Once a decision exists, the run is busy making the approved changes, not waiting.
        status = values.get("status", "running")
        if state.next and status not in FINAL_STATUSES and values.get("decision") is None:
            status = AWAITING_APPROVAL
        self._update_status(run, status, values.get("stop_reason"))

        analysis = values.get("analysis")
        proposed = values.get("proposed_actions", [])
        if status == AWAITING_APPROVAL:
            # While paused, the proposals are only in the pause payload; they are saved when the run resumes.
            proposed = _pending_proposals(state) or proposed
        return {
            "run_id": run_id,
            "ticket_id": run.ticket_id,
            "status": status,
            "stop_reason": values.get("stop_reason"),
            "error": values.get("error"),
            "research_rounds": values.get("research_rounds", 0),
            # Sources show the title and file, not the passage text, to keep responses small.
            "sources": [
                {"chunk_id": e["chunk_id"], "title": e["title"], "filename": e["filename"], "score": e["score"]}
                for e in values.get("evidence", [])
            ],
            "analysis": analysis,
            "proposed_actions": proposed,
            "decision": values.get("decision"),
            "applied": values.get("applied", []),
            "apply_error": values.get("apply_error"),
            "events": values.get("events", []),
        }

    def decide(self, run_id: str, decision: str, reviewer_id: int) -> dict:
        run = self._load_run(run_id)
        current = self.snapshot(run_id)
        if current["status"] != AWAITING_APPROVAL:
            raise WorkflowNotAwaitingDecisionError(run_id, current["status"])

        config = {"configurable": {"thread_id": run_id}}
        self.graph.invoke(Command(resume={"decision": decision, "reviewer_id": reviewer_id}), config)
        return self.snapshot(run.id)

    def _load_run(self, run_id: str) -> WorkflowRun:
        run = self.db.get(WorkflowRun, run_id)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        return run

    def _save_run(self, run: WorkflowRun) -> None:
        self.db.add(run)
        self.db.commit()

    def _update_status(self, run: WorkflowRun, status: str, stop_reason: str | None) -> None:
        if run.status != status or run.stop_reason != stop_reason:
            run.status = status
            run.stop_reason = stop_reason
            self.db.commit()
