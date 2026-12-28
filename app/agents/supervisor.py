"""The supervisor's rules: which agent runs next, or when to stop. Plain functions, so they are easy to test."""

from app.agents.events import log_event
from app.workflows.state import AgentAnalysis, WorkflowState

# How many searches a run may make. After the last one, a ticket without a good answer goes to a person.
MAX_RESEARCH_ROUNDS = 2
# Below this confidence the AI is not trusted to recommend anything, so a person takes over.
MIN_CONFIDENCE = 0.6
# A reviewer can ask for a new plan this many times. Then they have to approve or reject.
MAX_PLAN_CHANGES = 3


def supervise(state: WorkflowState) -> dict:
    """Decide the next step. Returns the next step and, when stopping, the final status and reason."""
    if state.get("error"):
        return _stop("failed", state["error"])

    if state.get("analysis") is None:
        if not state.get("evidence"):
            if state.get("research_rounds", 0) < MAX_RESEARCH_ROUNDS:
                return _go("research")
            return _stop(
                "escalated",
                "No knowledge base passages or resolved tickets matched this ticket, so a person should take it.",
            )
        return _go("analysis")

    analysis = AgentAnalysis.model_validate(state["analysis"])
    if state.get("decision") is None and analysis.search_again_for and _is_unsure(analysis):
        if state.get("research_rounds", 0) < MAX_RESEARCH_ROUNDS:
            return _go("research")  # the analysis agent asked for passages about something else
    if _is_unsure(analysis):
        return _stop(
            "escalated",
            "The AI is not confident enough to recommend a resolution, so a person should take it.",
        )

    decision = state.get("decision")
    if decision is None:
        return _go("execution")  # proposes actions and waits for a person to decide

    if decision["decision"] == "request_changes":
        return _go("analysis")  # a new answer that follows the reviewer's note, then a new plan to review

    if decision["decision"] == "approve":
        if state.get("apply_error"):
            return _stop("failed", state["apply_error"])
        if len(state.get("applied", [])) < len(state.get("proposed_actions", [])):
            return _go("apply")  # the approved actions are made through the MCP tools
        return _stop("completed", "A support agent approved the proposed actions, and they were made.")
    return _stop("rejected", "A support agent rejected the proposed actions.")


def _is_unsure(analysis: AgentAnalysis) -> bool:
    return analysis.escalate or analysis.confidence < MIN_CONFIDENCE


def _go(step: str) -> dict:
    return {"next_step": step}


def _stop(status: str, reason: str) -> dict:
    return {"next_step": "stop", "status": status, "stop_reason": reason}


def supervisor_node(state: WorkflowState) -> dict:
    decision = supervise(state)
    detail = decision.get("stop_reason") or f"next: {decision['next_step']}"
    return {**decision, "events": [log_event("supervisor", "decided", detail)]}
