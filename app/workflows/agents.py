"""The four agents. Each reads the shared state and returns only the fields it changes.

- supervisor: decides the next step (see routing.py)
- research: searches the knowledge base and earlier resolved tickets for evidence
- analysis: asks the AI for a structured answer based on that evidence
- execution: proposes the actions. It never performs them before a person approves.
- apply: after an approval, makes the approved changes through the MCP tool server.
"""

import json
import logging
import re
import time
from datetime import datetime, timezone

from langgraph.types import interrupt

from app.core.exceptions import AIProviderError
from app.core.redaction import redact
from app.integrations.base import AIProvider, ChatMessage
from app.workflows.mcp_client import ToolCallError
from app.workflows.prompts import ANALYSIS_PROMPT, CHANGES_PROMPT
from app.workflows.routing import supervise
from app.workflows.state import AgentAnalysis, Evidence, ProposedAction, WorkflowState
from support_mcp.catalog import BY_NAME, EXECUTION_TOOLS

logger = logging.getLogger(__name__)

RESEARCH_TOP_K = 4
# Added to a ticket number, so it can never be the number of a knowledge base passage.
RESOLVED_TICKET_IDS = 1_000_000_000


def log_event(agent: str, event: str, detail: str, started: float | None = None, **extra) -> dict:
    """One log line. started is the time.monotonic() at which the work began."""
    line = {
        "agent": agent,
        "event": event,
        "at": datetime.now(timezone.utc).isoformat(),
        "detail": redact(detail),
        **extra,
    }
    if started is not None:
        line["duration_ms"] = round((time.monotonic() - started) * 1000)
    return line


def supervisor_node(state: WorkflowState) -> dict:
    decision = supervise(state)
    detail = decision.get("stop_reason") or f"next: {decision['next_step']}"
    return {**decision, "events": [log_event("supervisor", "decided", detail)]}


def make_research_agent(retriever, resolved_tickets=None):
    """resolved_tickets: a ResolvedTicketSearch, or None to search only the knowledge base."""

    def research(state: WorkflowState) -> dict:
        started = time.monotonic()
        rounds = state.get("research_rounds", 0) + 1
        # The first search uses the whole ticket. A second one uses the words the analysis agent asked for,
        # or only the subject if nothing was found at all.
        wanted = (state.get("analysis") or {}).get("search_again_for")
        query = wanted or (state["subject"] if rounds > 1 else f"{state['subject']} {state['description']}")
        result = retriever.search(query, top_k=RESEARCH_TOP_K, use_cache=False)
        evidence = [
            Evidence(
                chunk_id=c.chunk_id,
                filename=c.filename,
                title=c.title,
                content=c.content,
                score=c.rerank_score,
            ).model_dump()
            for c in result.candidates
            if c.matched_terms > 0
        ]
        earlier = resolved_tickets.search(query, exclude_ticket_id=state["ticket_id"]) if resolved_tickets else []
        evidence += [
            Evidence(
                chunk_id=RESOLVED_TICKET_IDS + t.ticket_id,
                filename=f"ticket-{t.ticket_id}",
                title=f"Resolved ticket #{t.ticket_id}",
                content=t.content,
                score=t.score,
            ).model_dump()
            for t in earlier
        ]
        found = f"round {rounds}: {len(evidence) - len(earlier)} passages, {len(earlier)} resolved tickets"
        # New passages come first. The earlier ones stay, because they may still help.
        new = {e["chunk_id"] for e in evidence}
        evidence += [e for e in state.get("evidence", []) if e["chunk_id"] not in new]
        return {
            "research_rounds": rounds,
            "evidence": evidence,
            "analysis": None,  # the new passages need a new analysis
            "events": [log_event("research", "searched", found, started)],
        }

    return research


def _passages_text(evidence: list[dict]) -> str:
    if not evidence:
        return "(none)"
    return "\n\n".join(f"[{e['chunk_id']}] {e['title']} ({e['filename']})\n{e['content']}" for e in evidence)


def _parse_analysis(text: str) -> AgentAnalysis:
    """Reads the AI's JSON answer. Code fences are removed first. Anything else is refused."""
    cleaned = re.sub(r"^```(?:json)?\s*|\s*```$", "", text.strip())
    return AgentAnalysis.model_validate(json.loads(cleaned))


def _failed_calls(provider: AIProvider) -> list[dict]:
    """A log line for each failed try of the latest AI call. The provider wrapper retries by itself."""
    return [
        log_event("analysis", "call_failed", f"try {number}, {f['provider']} {f['model']}: {f['error']}")
        for number, f in enumerate(getattr(provider, "failures", []), start=1)
    ]


def make_analysis_agent(provider: AIProvider):
    def analyse(state: WorkflowState) -> dict:
        evidence = state.get("evidence", [])
        prompt = ANALYSIS_PROMPT.format(
            subject=state["subject"],
            description=state["description"],
            passages=_passages_text(evidence),
        )
        requests = [r["note"] for r in state.get("approvals", []) if r["decision"] == "request_changes"]
        if requests:
            prompt += CHANGES_PROMPT.format(
                previous=(state.get("analysis") or {}).get("recommended_resolution", "(none)"),
                requests="\n".join(f"- {note}" for note in requests),
            )
        started = time.monotonic()
        try:
            turn = provider.chat([ChatMessage(role="user", content=prompt)], [])
            analysis = _parse_analysis(turn.text or "")
        except AIProviderError:
            return {
                "error": "The AI could not analyze this ticket. A person should take it.",
                "retryable": True,
                "events": [*_failed_calls(provider), log_event("analysis", "failed", "AI provider error", started)],
            }
        except (ValueError, json.JSONDecodeError):
            return {
                "error": "The AI's answer could not be read. A person should take it.",
                "retryable": True,
                "events": [
                    *_failed_calls(provider),
                    log_event("analysis", "failed", "answer was not valid JSON", started),
                ],
            }

        known = {e["chunk_id"] for e in evidence}
        cited = [chunk for chunk in analysis.sources_used if chunk in known]
        if not cited:
            # An answer that cites no real passage is not grounded, so it goes to a person.
            analysis.escalate = True
            analysis.uncertainty = (analysis.uncertainty + " No knowledge base passage supports this answer.").strip()
        analysis.sources_used = cited
        return {
            "analysis": analysis.model_dump(),
            "decision": None,  # a new answer needs a new decision
            "proposed_actions": [],
            "events": [
                *_failed_calls(provider),
                log_event(
                    "analysis", "analysed", f"confidence {analysis.confidence:.2f}, {len(cited)} sources", started
                ),
            ],
        }

    return analyse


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
