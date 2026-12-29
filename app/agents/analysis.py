"""The analysis agent: asks the AI for a structured answer based on the evidence."""

import json
import re
import time

from app.agents.events import log_event
from app.agents.prompts import ANALYSIS_PROMPT, CHANGES_PROMPT
from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage
from app.workflows.state import AgentAnalysis, WorkflowState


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
