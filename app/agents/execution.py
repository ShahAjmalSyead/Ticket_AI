"""The execution agent.

- execution: proposes the actions. It never performs them before a person approves.
- apply: after an approval, makes the approved changes through the MCP tool server.
"""

import logging
import time

from langgraph.types import interrupt

from app.agents.events import log_event
from app.core.redaction import redact
from app.mcp_client.client import ToolCallError
from app.workflows.state import AgentAnalysis, ProposedAction, WorkflowState
from mcp_server.catalog import BY_NAME, EXECUTION_TOOLS

logger = logging.getLogger(__name__)

# The longest note that the MCP tool and the support system accept.
MAX_NOTE_LENGTH = 2000


def plan_actions(state: WorkflowState) -> list[ProposedAction]:
    analysis = AgentAnalysis.model_validate(state["analysis"])
    ticket_id = state["ticket_id"]
    note = f"AI suggestion: {analysis.recommended_resolution}"
    if len(note) > MAX_NOTE_LENGTH:
        note = note[: MAX_NOTE_LENGTH - 1] + "…"  # the reviewer sees and approves this shorter text
    return [
        ProposedAction(
            action="add_internal_note",
            ticket_id=ticket_id,
            value=note,
            reason="Record what the AI found, for the support agent",
        ),
        ProposedAction(
            action="set_status",
            ticket_id=ticket_id,
            value="Needs Information" if analysis.needs_customer_info else "Under Review",
            reason="Show the customer that the ticket is being handled",
        ),
    ]


def execution_node(state: WorkflowState) -> dict:
    proposals = [action.model_dump() for action in plan_actions(state)]
    # The graph pauses here. It resumes only when a support agent sends a decision.
    answer = interrupt({"proposed_actions": proposals})
    # This function runs again from the top after the pause, so both lines get the time things really happened.
    waiting_since = state["events"][-1]["at"]
    return {
        "proposed_actions": proposals,
        "decision": answer,
        "approvals": [answer],
        "events": [
            log_event("execution", "waiting_for_approval", f"{len(proposals)} proposed actions", at=waiting_since),
            log_event("reviewer", answer["decision"], f"plan version {answer['plan_version']}", at=answer["at"]),
        ],
    }


# Which MCP tool makes each kind of proposed change.
ACTION_TOOLS = {"add_internal_note": "add_internal_note", "set_status": "update_ticket_status"}
# A call that failed for a passing reason (timeout, server down) is tried this many times in total.
MAX_TOOL_ATTEMPTS = 2
TOOL_RETRY_WAIT_SECONDS = 0.5


def _tool_arguments(index: int, proposal: dict, run_id: str) -> tuple[str, dict]:
    name = ACTION_TOOLS[proposal["action"]]
    if name == "add_internal_note":
        # The key makes a repeated call add the note only once.
        return name, {
            "ticket_id": proposal["ticket_id"],
            "text": proposal["value"],
            "run_id": run_id,
            "idempotency_key": f"{run_id}:{index}",
        }
    return name, {"ticket_id": proposal["ticket_id"], "status": proposal["value"], "run_id": run_id}


def make_apply_agent(tools):
    """Makes the approved changes through the MCP tools. Stops at the first failure.

    It makes one change each time it runs, and the supervisor sends the run back here for the next one.
    So progress is saved after every change, and a restart never repeats a change that was saved.
    """

    def apply(state: WorkflowState) -> dict:
        run_id = state["run_id"]
        proposals = state.get("proposed_actions", [])
        applied = list(state.get("applied", []))
        done = {entry["index"] for entry in applied}
        index = next(i for i in range(len(proposals)) if i not in done)
        name, arguments = _tool_arguments(index, proposals[index], run_id)
        if name not in EXECUTION_TOOLS:
            return {
                "apply_error": "A proposed action uses a tool this workflow may not call.",
                "retryable": False,
                "events": [log_event("apply", "refused", name, action_index=index)],
            }

        # A write is only sent again if the catalog says that repeating it is harmless.
        max_attempts = MAX_TOOL_ATTEMPTS if BY_NAME[name].retryable else 1
        events = []
        for attempt in range(1, max_attempts + 1):
            started = time.monotonic()
            about = {"action_index": index, "attempt": attempt}
            try:
                tools.call(name, arguments)
            except ToolCallError as exc:
                logger.warning("Workflow %s: %s try %d failed (%s).", run_id, name, attempt, exc.code)
                if exc.transient and attempt < max_attempts:
                    events.append(log_event("apply", "retrying", f"{name}: {exc.code}, try {attempt}", started, **about))
                    time.sleep(TOOL_RETRY_WAIT_SECONDS)
                    continue
                events.append(log_event("apply", "failed", f"{name}: {exc.code}, try {attempt}", started, **about))
                stopped = f"Stopped after {len(applied)} of {len(proposals)} approved actions"
                return {
                    "apply_error": f"{stopped}: {redact(exc.message)}",
                    "retryable": exc.transient,
                    "events": events,
                }
            events.append(
                log_event("apply", "applied", f"{name} on ticket {proposals[index]['ticket_id']}", started, **about)
            )
            return {"applied": [*applied, {"index": index, "tool": name}], "events": events}
        raise AssertionError("unreachable")

    return apply
