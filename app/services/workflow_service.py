"""Starts agent workflow runs, shows their progress, and resumes them after a person decides. No HTTP here."""

import logging
import uuid
from collections import Counter
from collections.abc import Generator, Iterator
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone

from langgraph.types import Command
from sqlalchemy import or_, update
from sqlalchemy.orm import Session

from app.core.exceptions import (
    ApprovalNotFoundError,
    TicketNotFoundError,
    TooManyPlanChangesError,
    WorkflowBusyError,
    WorkflowCannotContinueError,
    WorkflowNotAwaitingDecisionError,
    WorkflowNotFinishedError,
    WorkflowPlanChangedError,
    WorkflowRunNotFoundError,
)
from app.core.redaction import redact
from app.models.ticket import Ticket
from app.models.user import User
from app.models.workflow import WorkflowRun
from app.repositories.ticket_repository import TicketRepository
from app.repositories.workflow_repository import WorkflowRunRepository
from app.workflows.agents import log_event
from app.workflows.routing import MAX_PLAN_CHANGES

logger = logging.getLogger(__name__)

AWAITING_APPROVAL = "awaiting_approval"
FINAL_STATUSES = ("completed", "rejected", "escalated", "failed")
DECIDED = {"approve": "approved", "reject": "rejected", "request_changes": "changes_requested"}
INTERRUPTED = "interrupted"  # the server stopped in the middle of the run
# How long a run stays reserved after its latest step. Longer than the slowest step: an AI call with all
# its retries and the fallback. After a crash, the run can be continued once this time has passed.
BUSY_FOR = timedelta(minutes=4)


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _config(run_id: str) -> dict:
    return {"configurable": {"thread_id": run_id}}


def _last(steps: Generator[dict, None, dict]) -> dict:
    """Run all steps without looking at the log lines. Returns the run."""
    while True:
        try:
            next(steps)
        except StopIteration as finished:
            return finished.value


def _pending_proposals(state) -> list[dict]:
    for task in state.tasks:
        for pause in task.interrupts:
            if isinstance(pause.value, dict) and "proposed_actions" in pause.value:
                return pause.value["proposed_actions"]
    return []


def _stats(events: list[dict], approvals: list[dict]) -> dict:
    """The numbers the dashboard shows about a run."""
    calls = [e for e in events if "attempt" in e]
    return {
        "tool_calls": len(calls),
        "failed_tool_calls": sum(e["event"] != "applied" for e in calls),
        "decisions": dict(Counter(a["decision"] for a in approvals)),
    }


def _task_plan(run: dict) -> list[dict]:
    """The steps every run is planned to take, and which of them were done."""
    actions = run["proposed_actions"]
    return [
        {"step": "Search the knowledge base and resolved tickets", "done": run["research_rounds"] > 0},
        {"step": "Find the likely cause and a resolution", "done": run["analysis"] is not None},
        {"step": "Propose changes and get a decision", "done": run["decision"] is not None},
        {"step": "Make the approved changes", "done": bool(actions) and len(run["applied"]) == len(actions)},
    ]


def _attempted_actions(run: dict) -> list[dict]:
    """What happened to each proposed action, and how many times it was tried."""
    done = {entry["index"] for entry in run["applied"]}
    calls = [e for e in run["events"] if "attempt" in e]
    result = []
    for index, action in enumerate(run["proposed_actions"]):
        attempts = sum(e["action_index"] == index for e in calls)
        outcome = "done" if index in done else "failed" if attempts else "not_attempted"
        result.append({"action": action["action"], "value": action["value"], "outcome": outcome, "attempts": attempts})
    return result


def _report(run: dict, ticket: dict) -> dict:
    """The final report of a finished run: what was found, what was decided, and what was really done."""
    analysis = run["analysis"] or {}
    documents: dict[str, dict] = {}  # each document once, even if several of its passages were found
    for source in run["sources"]:
        document = documents.setdefault(
            source["filename"], {"title": source["title"], "filename": source["filename"], "used": False}
        )
        document["used"] = document["used"] or source["chunk_id"] in analysis.get("sources_used", [])
    return {
        "ticket": ticket,
        "outcome": run["status"],
        "reason": run["stop_reason"],
        "started_at": run["started_at"],
        "finished_at": run["finished_at"],
        "task_plan": run["task_plan"],
        "sources": list(documents.values()),
        "likely_cause": analysis.get("likely_cause"),
        "recommended_resolution": analysis.get("recommended_resolution"),
        "confidence": analysis.get("confidence"),
        "uncertainty": analysis.get("uncertainty") or None,
        "actions": _attempted_actions(run),
        "approvals": run["approvals"],
        "failed_tries": sum(
            e["event"] == "call_failed" or ("attempt" in e and e["event"] != "applied") for e in run["events"]
        ),
    }


class WorkflowService:
    def __init__(self, graph, db: Session):
        self.graph = graph
        self.db = db
        self.tickets = TicketRepository(db)

    def start(self, ticket_id: int) -> dict:
        return _last(self.start_steps(ticket_id))

    def check_can_start(self, ticket_id: int) -> None:
        """Refuse a second run while the agents work on this ticket, for example after a double click."""
        if any(run.is_busy for run in WorkflowRunRepository(self.db).for_ticket(ticket_id)):
            raise WorkflowBusyError()

    def start_steps(self, ticket_id: int) -> Generator[dict, None, dict]:
        """Run the agents, yielding each log line as it happens. Returns the finished or paused run."""
        ticket = self._load_ticket(ticket_id)
        self.check_can_start(ticket_id)
        run_id = uuid.uuid4().hex
        first_state = self._first_state(run_id, ticket)
        self._save_run(WorkflowRun(id=run_id, ticket_id=ticket_id, status="running"))
        with self._reserved(run_id):
            return (yield from self._advance(run_id, first_state))

    def _first_state(self, run_id: str, ticket: Ticket) -> dict:
        return {
            "run_id": run_id,
            "ticket_id": ticket.id,
            "subject": ticket.subject,
            "description": ticket.description,
            # Kept as it was at the start, without the customer's name, email or message.
            "ticket_summary": {
                "subject": redact(ticket.subject),
                "category": ticket.category,
                "priority": ticket.priority,
                "summary": redact(ticket.summary) if ticket.summary else None,
            },
            "research_rounds": 0,
            "evidence": [],
            "analysis": None,
            "proposed_actions": [],
            "decision": None,
            "approvals": [],
            "applied": [],
            "apply_error": None,
            "status": "running",
            "error": None,
            "retryable": False,
            "events": [],
        }

    def _advance(self, run_id: str, graph_input) -> Generator[dict, None, dict]:
        """Let the graph work until it pauses or ends. Needs a reserved run (see _reserved)."""
        # "sync" saves each step before the next one starts, so a crash loses at most the step it was in.
        updates = self.graph.stream(graph_input, _config(run_id), stream_mode="updates", durability="sync")
        try:
            for update_ in updates:
                self._set_busy_until(run_id, _now() + BUSY_FOR)
                for changes in update_.values():
                    # The pause for approval arrives here too, as a tuple without log lines.
                    if isinstance(changes, dict):
                        yield from changes.get("events", [])
        except Exception as exc:
            # Everything up to the last step is saved, so the run can be continued. Only the kind of error
            # is logged: its text could hold customer data or a connection address.
            self.db.rollback()
            logger.error("Workflow %s was interrupted: %s", run_id, type(exc).__name__)
            self._add_recovery_line(run_id, "interrupted", type(exc).__name__)
        return self._snapshot(run_id, reserved_by_me=True)

    def resume(self, run_id: str, user: User) -> dict:
        """Continue a run that was cut short, from its last saved step."""
        self._load_run(run_id)
        with self._reserved(run_id):
            current = self._snapshot(run_id, reserved_by_me=True)
            if not current["can_continue"]:
                raise WorkflowCannotContinueError()
            graph_input = None  # None means: go on from the last checkpoint
            if current["status"] == "failed":
                # Clear the failure, then let the supervisor choose the step again.
                cleared = {"error": None, "apply_error": None, "retryable": False, "status": "running", "stop_reason": None}
                self.graph.update_state(_config(run_id), cleared, as_node="research")
            elif not self.graph.get_state(_config(run_id)).values:
                # The server stopped before the first step was saved.
                graph_input = self._first_state(run_id, self._load_ticket(current["ticket_id"]))
            logger.warning("Workflow %s is continued after: %s", run_id, current["status"])
            self._add_recovery_line(run_id, "continued", f"by {user.full_name}, after: {current['status']}")
            return _last(self._advance(run_id, graph_input))

    def snapshot(self, run_id: str) -> dict:
        return self._snapshot(run_id)

    def report(self, run_id: str) -> dict:
        report = self._snapshot(run_id)["report"]
        if report is None:
            raise WorkflowNotFinishedError()
        return report

    def approvals(self, run_id: str) -> list[dict]:
        """Every plan of the run that was decided on, and the one that is waiting now."""
        run = self._snapshot(run_id)
        result = [
            {
                "id": number,
                "status": DECIDED[review["decision"]],
                "proposed_actions": None,
                "note": review.get("note"),
                "reviewer_name": review.get("reviewer_name"),
                "decided_at": review.get("at"),
            }
            for number, review in enumerate(run["approvals"], start=1)
        ]
        if run["status"] == AWAITING_APPROVAL:
            waiting = {"id": run["plan_version"], "status": "pending"}
            result.append({**waiting, "note": None, "reviewer_name": None, "decided_at": None})
        # After a request for changes the old plan is gone, until the new one waits here.
        if result and result[-1]["status"] != "changes_requested":
            result[-1]["proposed_actions"] = run["proposed_actions"]
        return result

    def decide_approval(self, run_id: str, approval_id: int, decision: str, reviewer: User, note: str | None) -> dict:
        if approval_id not in [approval["id"] for approval in self.approvals(run_id)]:
            raise ApprovalNotFoundError(approval_id)
        return self.decide(run_id, decision, reviewer, note, plan_version=approval_id)

    def _snapshot(self, run_id: str, reserved_by_me: bool = False) -> dict:
        run = self._load_run(run_id)
        state = self.graph.get_state(_config(run_id))
        values = state.values

        # Only a run that is paused with a plan is waiting for a person. While it is paused, the plan is
        # only in the pause itself; it is saved in the state when the run resumes.
        status = values.get("status", "running")
        pending = _pending_proposals(state)
        if pending and status not in FINAL_STATUSES:
            status = AWAITING_APPROVAL
        # A finished run ended at its last log line, whenever somebody looks at it.
        events = values.get("events", [])
        finished_at = datetime.fromisoformat(events[-1]["at"]) if status in FINAL_STATUSES and events else None
        stats = _stats(events, values.get("approvals", []))
        self._update_status(run, status, values.get("stop_reason"), finished_at, stats)
        if status == "running" and (reserved_by_me or not run.is_busy):
            status = INTERRUPTED

        proposed = pending if status == AWAITING_APPROVAL else values.get("proposed_actions", [])
        # Runs from before the approval history existed only have their last decision.
        decision = values.get("decision")
        approvals = values.get("approvals") or ([decision] if decision else [])
        result = {
            "run_id": run_id,
            "ticket_id": run.ticket_id,
            "status": status,
            "started_at": run.created_at,
            "updated_at": run.updated_at,
            "finished_at": run.finished_at,
            "current_step": state.next[0] if state.next else None,
            "busy_until": run.busy_until if status == "running" else None,
            "can_continue": status == INTERRUPTED or (status == "failed" and bool(values.get("retryable"))),
            "stop_reason": values.get("stop_reason"),
            "error": values.get("error"),
            "research_rounds": values.get("research_rounds", 0),
            # Sources show the title and file, not the passage text, to keep responses small.
            "sources": [
                {"chunk_id": e["chunk_id"], "title": e["title"], "filename": e["filename"], "score": e["score"]}
                for e in values.get("evidence", [])
            ],
            "analysis": values.get("analysis"),
            "plan_version": 1 + sum(a["decision"] == "request_changes" for a in approvals),
            "proposed_actions": proposed,
            "decision": decision,
            "approvals": approvals,
            "applied": values.get("applied", []),
            "apply_error": values.get("apply_error"),
            "events": sorted([*events, *(run.recovery_log or [])], key=lambda e: datetime.fromisoformat(e["at"])),
        }
        result["task_plan"] = _task_plan(result)
        ticket = values.get("ticket_summary") or {"subject": redact(values.get("subject", ""))}
        result["report"] = _report(result, ticket) if status in FINAL_STATUSES else None
        return result

    def decide(
        self,
        run_id: str,
        decision: str,
        reviewer: User,
        note: str | None = None,
        plan_version: int | None = None,
    ) -> dict:
        self._load_run(run_id)
        # Reserved before the checks, so two people cannot both decide on the same plan.
        with self._reserved(run_id):
            current = self._snapshot(run_id, reserved_by_me=True)
            if current["status"] != AWAITING_APPROVAL:
                raise WorkflowNotAwaitingDecisionError(run_id, current["status"])
            if plan_version is not None and plan_version != current["plan_version"]:
                raise WorkflowPlanChangedError()
            if decision == "request_changes" and current["plan_version"] > MAX_PLAN_CHANGES:
                raise TooManyPlanChangesError(MAX_PLAN_CHANGES)

            review = {
                "decision": decision,
                "note": note or None,
                "plan_version": current["plan_version"],
                "reviewer_id": reviewer.id,
                "reviewer_name": reviewer.full_name,
                "at": _now().isoformat(),
            }
            return _last(self._advance(run_id, Command(resume=review)))

    # ---- Reserving a run ----

    @contextmanager
    def _reserved(self, run_id: str) -> Iterator[None]:
        """Only one request at a time may work on a run. The database decides who gets it."""
        now = _now()
        free = or_(WorkflowRun.busy_until.is_(None), WorkflowRun.busy_until < now)
        if not self._set_busy_until(run_id, now + BUSY_FOR, free):
            raise WorkflowBusyError()
        try:
            yield
        finally:
            self.db.rollback()
            self._set_busy_until(run_id, None)

    def _set_busy_until(self, run_id: str, until: datetime | None, *conditions) -> bool:
        changed = self.db.execute(
            update(WorkflowRun)
            .where(WorkflowRun.id == run_id, *conditions)
            .values(busy_until=until, updated_at=WorkflowRun.updated_at)
            .execution_options(synchronize_session=False)
        ).rowcount
        self.db.commit()
        return changed == 1

    def _add_recovery_line(self, run_id: str, event: str, detail: str) -> None:
        run = self._load_run(run_id)
        run.recovery_log = [*(run.recovery_log or []), log_event("system", event, detail)]
        self.db.commit()

    def _load_ticket(self, ticket_id: int) -> Ticket:
        ticket = self.tickets.get_by_id(ticket_id)
        if ticket is None:
            raise TicketNotFoundError(ticket_id)
        return ticket

    def _load_run(self, run_id: str) -> WorkflowRun:
        run = self.db.get(WorkflowRun, run_id)
        if run is None:
            raise WorkflowRunNotFoundError(run_id)
        return run

    def _save_run(self, run: WorkflowRun) -> None:
        self.db.add(run)
        self.db.commit()

    def _update_status(
        self,
        run: WorkflowRun,
        status: str,
        stop_reason: str | None,
        finished_at: datetime | None,
        stats: dict,
    ) -> None:
        saved = (run.status, run.stop_reason, run.finished_at is None, run.stats)
        if saved != (status, stop_reason, finished_at is None, stats):
            run.stats = stats
            run.status = status
            run.stop_reason = stop_reason
            run.finished_at = finished_at
            self.db.commit()
