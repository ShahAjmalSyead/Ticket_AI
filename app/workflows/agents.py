"""The four agents. Each reads the shared state and returns only the fields it changes.

- supervisor: decides the next step (see routing.py)
- research: searches the knowledge base for evidence
- analysis: asks the AI for a structured answer based on that evidence
- execution: proposes the actions. It never performs them before a person approves.
- apply: after an approval, makes the approved changes through the MCP tool server.
"""

import json
import re
from datetime import datetime, timezone

from langgraph.types import interrupt

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage
from app.workflows.mcp_client import ToolCallError
from app.workflows.prompts import ANALYSIS_PROMPT
from app.workflows.routing import supervise
from app.workflows.state import AgentAnalysis, Evidence, ProposedAction, WorkflowState
from support_mcp.catalog import EXECUTION_TOOLS

RESEARCH_TOP_K = 4


def _event(agent: str, event: str, detail: str) -> dict:
    return {
        "agent": agent,
        "event": event,
        "at": datetime.now(timezone.utc).isoformat(),
        "detail": detail,
    }


def supervisor_node(state: WorkflowState) -> dict:
    decision = supervise(state)
    detail = decision.get("stop_reason") or f"next: {decision['next_step']}"
    return {**decision, "events": [_event("supervisor", "decided", detail)]}


def make_research_agent(retriever):
    def research(state: WorkflowState) -> dict:
        rounds = state.get("research_rounds", 0) + 1
        # The first search uses the whole ticket. A retry uses only the subject, to find looser matches.
        query = state["subject"] if rounds > 1 else f"{state['subject']} {state['description']}"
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
        return {
            "research_rounds": rounds,
            "evidence": evidence,
            "events": [_event("research", "searched", f"round {rounds}: {len(evidence)} passages")],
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


def make_analysis_agent(provider: AIProvider):
    def analyse(state: WorkflowState) -> dict:
        evidence = state.get("evidence", [])
        prompt = ANALYSIS_PROMPT.format(
            subject=state["subject"],
            description=state["description"],
            passages=_passages_text(evidence),
        )
        try:
            turn = provider.chat([ChatMessage(role="user", content=prompt)], [])
            analysis = _parse_analysis(turn.text or "")
        except AIProviderError:
            return {
                "error": "The AI could not analyze this ticket. A person should take it.",
                "events": [_event("analysis", "failed", "AI provider error")],
            }
        except (ValueError, json.JSONDecodeError):
            return {
                "error": "The AI's answer could not be read. A person should take it.",
                "events": [_event("analysis", "failed", "answer was not valid JSON")],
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
            "events": [_event("analysis", "analysed", f"confidence {analysis.confidence:.2f}, {len(cited)} sources")],
        }

    return analyse


def plan_actions(state: WorkflowState) -> list[ProposedAction]:
    analysis = AgentAnalysis.model_validate(state["analysis"])
    ticket_id = state["ticket_id"]
    return [
        ProposedAction(
            action="add_internal_note",
            ticket_id=ticket_id,
            value=f"AI suggestion: {analysis.recommended_resolution}",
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
    return {
        "proposed_actions": proposals,
        "decision": answer,
        "events": [_event("execution", "waiting_for_approval", f"{len(proposals)} proposed actions")],
    }


# Which MCP tool makes each kind of proposed change.
ACTION_TOOLS = {"add_internal_note": "add_internal_note", "set_status": "update_ticket_status"}
# A call that failed for a passing reason (timeout, server down) is tried this many times in total.
MAX_TOOL_ATTEMPTS = 2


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


def _call_tool(tools, name: str, arguments: dict) -> dict:
    for attempt in range(1, MAX_TOOL_ATTEMPTS + 1):
        try:
            return tools.call(name, arguments)
        except ToolCallError as exc:
            if not exc.transient or attempt == MAX_TOOL_ATTEMPTS:
                raise
    raise AssertionError("unreachable")


def make_apply_agent(tools):
    """Makes the approved changes through the MCP tools, one at a time. Stops at the first failure."""

    def apply(state: WorkflowState) -> dict:
        run_id = state["run_id"]
        proposals = state.get("proposed_actions", [])
        applied = list(state.get("applied", []))
        done = {entry["index"] for entry in applied}
        events = []
        for index, proposal in enumerate(proposals):
            if index in done:
                continue  # already made before a restart: never made twice
            name, arguments = _tool_arguments(index, proposal, run_id)
            if name not in EXECUTION_TOOLS:
                return {"applied": applied, "apply_error": "A proposed action uses a tool this workflow may not call.",
                        "events": [_event("apply", "refused", name)]}
            try:
                _call_tool(tools, name, arguments)
            except ToolCallError as exc:
                events.append(_event("apply", "failed", f"{name}: {exc.code}"))
                return {
                    "applied": applied,
                    "apply_error": f"Stopped after {len(applied)} of {len(proposals)} approved actions: {exc.message}",
                    "events": events,
                }
            applied.append({"index": index, "tool": name})
            events.append(_event("apply", "applied", f"{name} on ticket {proposal['ticket_id']}"))
        return {"applied": applied, "events": events}

    return apply
