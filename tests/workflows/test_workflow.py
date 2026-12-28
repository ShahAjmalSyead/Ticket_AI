"""The agent workflow: routing, research retries, approval pauses, decisions and failure handling.

The AI is replaced by a fake that reads the passage numbers from its prompt, so an answer can cite
real passages without the test knowing their IDs in advance.
"""

import json
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from langgraph.types import Command
from pydantic import ValidationError

from app.api.tickets import get_ai_provider
from app.api.agent_runs import get_tool_client
from app.core.exceptions import AIProviderError
from app.core.redaction import redact
from app.integrations.base import AIProvider, ProviderTurn
from app.integrations.resilience import ResilientProvider
from app.main import app
from app.models.user import Role
from app.models.workflow import WorkflowRun
from app.services.resolved_tickets import ResolvedTicketSearch
from app.agents.analysis import make_analysis_agent
from app.agents.execution import make_apply_agent
from app.agents.research import make_research_agent
from app.workflows.graph import build_graph
from app.mcp_client.client import ToolCallError
from app.agents.supervisor import MAX_PLAN_CHANGES, MAX_RESEARCH_ROUNDS, MIN_CONFIDENCE, supervise
from app.workflows.state import AgentAnalysis, Evidence, ProposedAction
from mcp_server.catalog import BY_NAME
from tests.conftest import TestingSession
from tests.mcp_helpers import InProcessTools
from tests.permissions.test_access import make_user, sign_in, customer
from tests.permissions.test_roles import assign, service, team  # noqa: F401

SAMPLES = Path(__file__).resolve().parents[2] / "knowledge_base"


class PromptAwareProvider(AIProvider):
    """Builds its answer from the prompt: cites the first passage it can see, unless told otherwise."""

    name = "prompt-aware"
    model = "prompt-aware-model"

    def __init__(self, **answer):
        self.answer = {
            "likely_cause": "The card was declined by the bank.",
            "confidence": 0.9,
            "recommended_resolution": "Ask the customer to check the card and try again.",
            "needs_customer_info": False,
            "escalate": False,
            "uncertainty": "",
            "cite_first": True,
        }
        self.answer.update(answer)
        self.calls = 0
        self.raise_error: Exception | None = None

    def chat(self, messages, tools) -> ProviderTurn:
        self.calls += 1
        if self.raise_error is not None:
            raise self.raise_error
        prompt = messages[0].content
        if isinstance(self.answer.get("raw"), str):
            return ProviderTurn(text=self.answer["raw"])
        passage_ids = [int(n) for n in re.findall(r"^\[(\d+)\]", prompt, re.MULTILINE)]
        data = {k: v for k, v in self.answer.items() if k not in ("cite_first", "raw")}
        data["sources_used"] = passage_ids[:1] if self.answer["cite_first"] else []
        return ProviderTurn(text=json.dumps(data))


def load_payment_guide(client, headers=None):
    response = client.post(
        "/api/knowledge/documents",
        files={"file": ("troubleshooting_payments.md", (SAMPLES / "troubleshooting_payments.md").read_bytes(), "text/markdown")},
        data={"title": "Payments", "document_type": "Troubleshooting", "category": "Billing"},
        headers=headers or {},
    )
    assert response.status_code == 201, response.text


def open_payment_ticket(client, subject="Card payment declined", description="My card payment was declined at checkout.", headers=None):
    response = client.post(
        "/api/tickets",
        json={
            "customer_name": "Ali Khan",
            "customer_email": "ali@example.com",
            "subject": subject,
            "description": description,
        },
        headers=headers or {},
    )
    return response.json()["id"]


@pytest.fixture
def provider():
    return PromptAwareProvider()


@pytest.fixture
def tools(client):
    """The MCP tools, run in-process against the same test database (see tests/mcp_helpers.py)."""
    return InProcessTools(client)


@pytest.fixture
def workflow(client, provider, tools):
    """Uses the admin test client, the sample payment guide, the fake AI and the in-process tools."""
    load_payment_guide(client)
    app.dependency_overrides[get_ai_provider] = lambda: provider
    app.dependency_overrides[get_tool_client] = lambda: tools
    yield client


# ---- The main path ----

def test_a_grounded_run_pauses_for_approval_with_proposed_actions(workflow, provider):
    ticket_id = open_payment_ticket(workflow)

    run = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()

    assert run["status"] == "awaiting_approval"
    assert [a["action"] for a in run["proposed_actions"]] == ["add_internal_note", "set_status"]
    assert all(a["requires_approval"] for a in run["proposed_actions"])
    assert run["sources"] and run["sources"][0]["filename"] == "troubleshooting_payments.md"
    assert run["analysis"]["sources_used"] == [run["sources"][0]["chunk_id"]]
    assert provider.calls == 1


def test_approving_completes_the_run_and_records_who_approved(workflow):
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    done = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"}).json()

    assert done["status"] == "completed"
    assert done["decision"]["decision"] == "approve"
    assert done["decision"]["reviewer_id"] == 1  # the admin test user


def test_rejecting_ends_the_run_as_rejected(workflow):
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    done = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "reject"}).json()

    assert done["status"] == "rejected"


def test_a_decided_run_cannot_be_decided_again(workflow):
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]
    workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"})

    again = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "reject"})

    assert again.status_code == 409


def test_the_run_shows_its_steps_in_order(workflow):
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    before = workflow.get(f"/api/workflows/{run_id}").json()
    assert [e["agent"] for e in before["events"]][:4] == ["supervisor", "research", "supervisor", "analysis"]

    done = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"}).json()
    assert [e["event"] for e in done["events"] if e["agent"] == "execution"] == ["waiting_for_approval"]


# ---- Stopping instead of inventing an answer ----

def test_no_matching_knowledge_is_searched_again_then_escalated(client, provider):
    ticket_id = open_payment_ticket(
        client, subject="Spaceship warranty", description="The warranty on my spaceship has expired."
    )
    app.dependency_overrides[get_ai_provider] = lambda: provider

    run = client.post(f"/api/workflows/tickets/{ticket_id}").json()

    assert run["status"] == "escalated"
    assert run["research_rounds"] == MAX_RESEARCH_ROUNDS
    assert provider.calls == 0  # the AI is never asked to guess


def test_low_confidence_is_escalated_without_proposed_actions(workflow, provider):
    provider.answer["confidence"] = 0.3
    ticket_id = open_payment_ticket(workflow)

    run = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()

    assert run["status"] == "escalated"
    assert run["proposed_actions"] == []


def test_the_ai_asking_for_a_person_is_escalated(workflow, provider):
    provider.answer["escalate"] = True
    ticket_id = open_payment_ticket(workflow)

    assert workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["status"] == "escalated"


def test_an_answer_that_cites_no_real_passage_is_escalated(workflow, provider):
    provider.answer["cite_first"] = False
    ticket_id = open_payment_ticket(workflow)

    run = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()

    assert run["status"] == "escalated"
    assert run["analysis"]["escalate"] is True


def test_an_ai_failure_fails_the_run_and_proposes_nothing(workflow, provider):
    provider.raise_error = AIProviderError("provider down", retryable=False)
    ticket_id = open_payment_ticket(workflow)

    run = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()

    assert run["status"] == "failed"
    assert run["proposed_actions"] == []
    assert "could not analyze" in run["error"]


def test_an_unreadable_ai_answer_fails_the_run(workflow, provider):
    provider.answer["raw"] = "Sure! Here is my answer, but it is not JSON."
    ticket_id = open_payment_ticket(workflow)

    run = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()

    assert run["status"] == "failed"
    assert "could not be read" in run["error"]


# ---- Access and errors ----

def test_only_staff_can_start_or_view_a_workflow(open_client, provider):
    make_user("agent@example.com", Role.SUPPORT_AGENT)
    agent = sign_in(open_client, "agent@example.com")
    load_payment_guide(open_client, headers=agent)
    headers = customer(open_client, "ali@example.com")
    app.dependency_overrides[get_ai_provider] = lambda: provider
    ticket_id = open_payment_ticket(open_client, headers=agent)

    assert open_client.post(f"/api/workflows/tickets/{ticket_id}").status_code == 401
    assert open_client.post(f"/api/workflows/tickets/{ticket_id}", headers=headers).status_code == 403


def test_a_customer_cannot_approve_a_run(open_client, provider):
    make_user("agent@example.com", Role.SUPPORT_AGENT)
    agent = sign_in(open_client, "agent@example.com")
    load_payment_guide(open_client, headers=agent)
    headers = customer(open_client, "ali@example.com")
    app.dependency_overrides[get_ai_provider] = lambda: provider
    ticket_id = open_payment_ticket(open_client, headers=agent)
    run_id = open_client.post(f"/api/workflows/tickets/{ticket_id}", headers=agent).json()["run_id"]

    response = open_client.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"}, headers=headers)

    assert response.status_code == 403


def test_unknown_ticket_and_run_are_not_found(workflow):
    assert workflow.post("/api/workflows/tickets/9999").status_code == 404
    assert workflow.get("/api/workflows/does-not-exist").status_code == 404
    assert workflow.post("/api/workflows/does-not-exist/decision", json={"decision": "approve"}).status_code == 404


def test_a_bad_decision_is_refused(workflow):
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    response = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "maybe"})

    assert response.status_code == 422


# ---- The supervisor's rules, on their own ----

def test_the_supervisor_searches_first_when_there_is_no_evidence():
    assert supervise({"research_rounds": 0, "evidence": []})["next_step"] == "research"


def test_the_supervisor_asks_for_analysis_once_there_is_evidence():
    result = supervise({"research_rounds": 1, "evidence": [{"chunk_id": 1}], "analysis": None})
    assert result["next_step"] == "analysis"


def test_the_supervisor_stops_with_a_failure_when_something_went_wrong():
    result = supervise({"error": "boom", "evidence": [{"chunk_id": 1}], "analysis": None})
    assert (result["next_step"], result["status"]) == ("stop", "failed")


def test_the_supervisor_searches_again_when_the_ai_asks_but_not_without_end():
    analysis = {"likely_cause": "?", "confidence": 0.2, "recommended_resolution": "?", "search_again_for": "team access"}
    state = {"evidence": [{"chunk_id": 1}], "analysis": analysis}
    assert supervise({**state, "research_rounds": 1})["next_step"] == "research"
    assert supervise({**state, "research_rounds": MAX_RESEARCH_ROUNDS})["status"] == "escalated"


def test_a_sure_answer_does_not_cause_another_search():
    analysis = {"likely_cause": "x", "confidence": 0.9, "recommended_resolution": "y", "search_again_for": "more"}
    state = {"evidence": [{"chunk_id": 1}], "analysis": analysis, "research_rounds": 1}
    assert supervise(state)["next_step"] == "execution"


def test_checkpoint_storage_is_prepared_at_startup_not_during_a_request(monkeypatch):
    """On PostgreSQL, preparing it inside a request waits for that request's own transaction, forever."""
    prepared = []
    monkeypatch.setattr("app.main.init_database", lambda engine: None)
    monkeypatch.setattr("app.main.get_checkpointer", lambda: prepared.append(True))
    monkeypatch.setattr("app.main.check_vectors", lambda: None)

    with TestClient(app):  # "with" runs the startup code
        assert prepared == [True]


# ---- Making the approved changes through the MCP tools ----

def test_approval_adds_the_note_and_sets_the_status_on_the_ticket(workflow, tools):
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    done = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"}).json()

    assert done["status"] == "completed"
    assert [name for name, _ in tools.calls] == ["add_internal_note", "update_ticket_status"]
    assert done["applied"] == [
        {"index": 0, "tool": "add_internal_note"},
        {"index": 1, "tool": "update_ticket_status"},
    ]
    assert workflow.get(f"/api/tickets/{ticket_id}").json()["status"] == "Under Review"
    notes = workflow.get(f"/api/tickets/{ticket_id}/notes").json()
    assert len(notes) == 1
    assert notes[0]["run_id"] == run_id
    assert notes[0]["text"].startswith("AI suggestion:")


def test_rejecting_calls_no_tools_and_changes_nothing(workflow, tools):
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "reject"})

    assert tools.calls == []
    assert workflow.get(f"/api/tickets/{ticket_id}").json()["status"] == "Open"
    assert workflow.get(f"/api/tickets/{ticket_id}/notes").json() == []


def test_a_refused_change_fails_the_run_and_is_not_retried(workflow, tools):
    tools.failures["add_internal_note"] = ToolCallError(
        "not_approved", "A support agent has not approved this workflow run", transient=False
    )
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    done = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"}).json()

    assert done["status"] == "failed"
    assert "has not approved" in done["stop_reason"]
    assert done["applied"] == []
    assert [name for name, _ in tools.calls] == ["add_internal_note"]  # the status change was never tried


def test_a_timeout_is_tried_again_and_then_succeeds(workflow, tools):
    tools.failures["update_ticket_status"] = [ToolCallError("timeout", "too slow", transient=True)]
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    done = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"}).json()

    assert done["status"] == "completed"
    assert [name for name, _ in tools.calls].count("update_ticket_status") == 2


def test_repeated_timeouts_stop_the_run_after_the_note_was_added(workflow, tools):
    tools.failures["update_ticket_status"] = [ToolCallError("timeout", "too slow", transient=True)] * 3
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]

    done = workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": "approve"}).json()

    assert done["status"] == "failed"
    assert "Stopped after 1 of 2 approved actions" in done["stop_reason"]
    assert done["applied"] == [{"index": 0, "tool": "add_internal_note"}]
    assert len(workflow.get(f"/api/tickets/{ticket_id}/notes").json()) == 1  # the note stays; nothing repeats it
    assert workflow.get(f"/api/tickets/{ticket_id}").json()["status"] == "Open"


def test_an_action_made_before_a_restart_is_not_made_again():
    class Recorder:
        def __init__(self):
            self.calls = []

        def call(self, name, arguments):
            self.calls.append(name)
            return {}

    proposals = [
        {"action": "add_internal_note", "ticket_id": 1, "value": "AI suggestion: x", "reason": "r"},
        {"action": "set_status", "ticket_id": 1, "value": "Under Review", "reason": "r"},
    ]
    state = {
        "run_id": "a" * 32,
        "proposed_actions": proposals,
        "applied": [{"index": 0, "tool": "add_internal_note"}],
    }
    recorder = Recorder()

    result = make_apply_agent(recorder)(state)

    assert recorder.calls == ["update_ticket_status"]
    assert result["applied"] == [{"index": 0, "tool": "add_internal_note"}, {"index": 1, "tool": "update_ticket_status"}]


# ---- Requesting changes, approval history, live progress and the final report ----

def start_run(workflow):
    ticket_id = open_payment_ticket(workflow)
    return ticket_id, workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]


def decide(workflow, run_id, decision, **extra):
    return workflow.post(f"/api/workflows/{run_id}/decision", json={"decision": decision, **extra})


def test_requesting_changes_makes_a_new_plan_that_needs_approval_again(workflow, provider, tools):
    ticket_id, run_id = start_run(workflow)
    prompts = []
    original = provider.chat
    provider.chat = lambda messages, tool_list: prompts.append(messages[0].content) or original(messages, tool_list)
    provider.answer["recommended_resolution"] = "Ask for the order number."

    changed = decide(workflow, run_id, "request_changes", note="Ask for the order number too").json()

    assert (changed["status"], changed["plan_version"], changed["decision"]) == ("awaiting_approval", 2, None)
    assert changed["proposed_actions"][0]["value"] == "AI suggestion: Ask for the order number."
    assert "Ask for the order number too" in prompts[0] and "check the card and try again" in prompts[0]
    assert tools.calls == []
    assert workflow.get(f"/api/tickets/{ticket_id}").json()["status"] == "Open"

    done = decide(workflow, run_id, "approve", plan_version=2).json()
    assert done["status"] == "completed"
    assert [(a["decision"], a["plan_version"], a["reviewer_name"]) for a in done["approvals"]] == [
        ("request_changes", 1, "Test Admin"),
        ("approve", 2, "Test Admin"),
    ]
    [note] = workflow.get(f"/api/tickets/{ticket_id}/notes").json()
    assert note["text"] == "AI suggestion: Ask for the order number."  # only the approved version


def test_requesting_changes_needs_a_note(workflow):
    _, run_id = start_run(workflow)
    assert decide(workflow, run_id, "request_changes").status_code == 422
    assert decide(workflow, run_id, "request_changes", note="   ").status_code == 422


def test_an_old_plan_cannot_be_approved(workflow, tools):
    _, run_id = start_run(workflow)
    decide(workflow, run_id, "request_changes", note="Shorter please")

    stale = decide(workflow, run_id, "approve", plan_version=1)

    assert stale.status_code == 409 and "has changed" in stale.json()["detail"]
    assert tools.calls == []


def test_changes_can_only_be_requested_a_few_times(workflow):
    _, run_id = start_run(workflow)
    for _ in range(MAX_PLAN_CHANGES):
        assert decide(workflow, run_id, "request_changes", note="Again").status_code == 200
    assert decide(workflow, run_id, "request_changes", note="Again").status_code == 409
    assert decide(workflow, run_id, "reject").json()["status"] == "rejected"


def test_an_ai_failure_after_requested_changes_fails_the_run_without_changes(workflow, provider, tools):
    _, run_id = start_run(workflow)
    provider.raise_error = AIProviderError("provider down", retryable=False)

    failed = decide(workflow, run_id, "request_changes", note="Try again").json()

    assert failed["status"] == "failed" and tools.calls == []


def test_a_finished_run_has_a_report_of_what_was_really_done(workflow, tools):
    tools.failures["update_ticket_status"] = ToolCallError("backend_500", "it broke", transient=False)
    _, run_id = start_run(workflow)
    assert workflow.get(f"/api/workflows/{run_id}").json()["report"] is None  # not finished yet

    report = decide(workflow, run_id, "approve").json()["report"]

    assert report["outcome"] == "failed"
    assert report["approvals"][-1]["reviewer_name"] == "Test Admin"
    assert [s["title"] for s in report["sources"] if s["used"]] == ["Payments"]
    assert [(a["action"], a["outcome"]) for a in report["actions"]] == [("add_internal_note", "done"), ("set_status", "failed")]


def test_progress_is_streamed_step_by_step(workflow):
    ticket_id = open_payment_ticket(workflow)

    response = workflow.post(f"/api/workflows/tickets/{ticket_id}/stream")

    blocks = [b.split("\n") for b in response.text.strip().split("\n\n")]
    events = [(b[0].removeprefix("event: "), json.loads(b[1].removeprefix("data: "))) for b in blocks]
    assert [d["agent"] for name, d in events if name == "log"] == [
        "supervisor", "research", "supervisor", "analysis", "supervisor",
    ]
    assert events[-1][0] == "done" and events[-1][1]["status"] == "awaiting_approval"
    # The log never holds the customer's text or email.
    log = json.dumps([d for name, d in events if name == "log"])
    assert "declined" not in log and "ali@example.com" not in log


def test_customers_cannot_reach_any_workflow_route(open_client):
    headers = customer(open_client, "ali@example.com")
    ticket = open_client.post("/api/tickets", json={"subject": "Help", "description": "Please"}, headers=headers).json()
    for method, path in [
        ("POST", f"/api/workflows/tickets/{ticket['id']}"),
        ("POST", f"/api/workflows/tickets/{ticket['id']}/stream"),
        ("GET", "/api/workflows/abc"),
        ("GET", f"/api/tickets/{ticket['id']}/history"),
        ("GET", f"/api/tickets/{ticket['id']}/replies"),
        ("GET", "/api/llm/traces"),
    ]:
        assert open_client.request(method, path, headers=headers).status_code == 403, path


# ---- Section H: log, retries, recovery after a restart, and the full report ----

def run_row(run_id):
    db = TestingSession()
    try:
        return db.get(WorkflowRun, run_id)
    finally:
        db.close()


def change_run(run_id, **changes):
    db = TestingSession()
    try:
        db.query(WorkflowRun).filter_by(id=run_id).update(changes)
        db.commit()
    finally:
        db.close()


def later(minutes):
    return datetime.now(timezone.utc) + timedelta(minutes=minutes)


class Crash(Exception):
    """Stands for the server stopping in the middle of a step."""


def test_the_log_records_start_end_and_how_long_steps_took(workflow):
    _, run_id = start_run(workflow)
    waiting = workflow.get(f"/api/workflows/{run_id}").json()
    assert waiting["started_at"] and waiting["finished_at"] is None
    assert waiting["current_step"] == "execution"

    done = decide(workflow, run_id, "approve").json()

    assert datetime.fromisoformat(done["finished_at"]) >= datetime.fromisoformat(done["started_at"])
    assert done["current_step"] is None
    timed = {e["event"] for e in done["events"] if "duration_ms" in e}
    assert {"searched", "analysed", "applied"} <= timed
    times = [e["at"] for e in done["events"]]
    assert times == sorted(times)
    # The end time belongs to the run, not to the moment somebody looked at it.
    assert workflow.get(f"/api/workflows/{run_id}").json()["finished_at"] == done["finished_at"]


def test_repeated_tool_calls_are_logged_and_counted(workflow, tools):
    tools.failures["update_ticket_status"] = [ToolCallError("timeout", "too slow", transient=True)]
    _, run_id = start_run(workflow)

    done = decide(workflow, run_id, "approve").json()

    calls = [(e["event"], e["action_index"], e["attempt"]) for e in done["events"] if e["agent"] == "apply"]
    assert calls == [("applied", 0, 1), ("retrying", 1, 1), ("applied", 1, 2)]
    assert [(a["outcome"], a["attempts"]) for a in done["report"]["actions"]] == [("done", 1), ("done", 2)]
    assert done["report"]["failed_tries"] == 1


def test_a_write_that_is_not_safe_to_repeat_is_sent_only_once(workflow, tools, monkeypatch):
    unsafe = replace(BY_NAME["update_ticket_status"], retryable=False)
    monkeypatch.setitem(BY_NAME, "update_ticket_status", unsafe)
    tools.failures["update_ticket_status"] = [ToolCallError("timeout", "too slow", transient=True)]
    _, run_id = start_run(workflow)

    assert decide(workflow, run_id, "approve").json()["status"] == "failed"
    assert [name for name, _ in tools.calls].count("update_ticket_status") == 1


def test_failed_ai_calls_are_logged_without_secrets(workflow, provider):
    provider.raise_error = AIProviderError("refused key sk-abcdefghijklmnop for ali@example.com", retryable=True)
    app.dependency_overrides[get_ai_provider] = lambda: ResilientProvider(provider, max_retries=1, sleep=lambda _: None)

    ticket_id = open_payment_ticket(workflow)
    run = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()

    failed_calls = [e["detail"] for e in run["events"] if e["event"] == "call_failed"]
    assert len(failed_calls) == 2 and provider.calls == 2  # one try plus one retry, no more
    assert "sk-abc" not in json.dumps(run["events"]) and "ali@example.com" not in json.dumps(run["events"])


def test_a_run_that_failed_for_a_passing_reason_can_be_continued(workflow, tools):
    down = ToolCallError("unavailable", "The support tool server could not be reached", transient=True)
    tools.failures["update_ticket_status"] = [down, down]
    ticket_id, run_id = start_run(workflow)
    failed = decide(workflow, run_id, "approve").json()
    assert (failed["status"], failed["can_continue"]) == ("failed", True)

    done = workflow.post(f"/api/workflows/{run_id}/continue").json()

    assert (done["status"], done["can_continue"]) == ("completed", False)
    assert [name for name, _ in tools.calls].count("add_internal_note") == 1  # the finished change is not repeated
    assert len(workflow.get(f"/api/tickets/{ticket_id}/notes").json()) == 1
    assert "by Test Admin" in next(e["detail"] for e in done["events"] if e["event"] == "continued")
    assert workflow.post(f"/api/workflows/{run_id}/continue").status_code == 409  # it is finished now


def test_an_ai_failure_can_be_continued_but_still_needs_approval(workflow, provider, tools):
    provider.raise_error = AIProviderError("provider down", retryable=False)
    ticket_id = open_payment_ticket(workflow)
    run_id = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()["run_id"]
    provider.raise_error = None

    continued = workflow.post(f"/api/workflows/{run_id}/continue").json()

    assert continued["status"] == "awaiting_approval" and continued["finished_at"] is None
    assert tools.calls == []


def test_a_refused_change_cannot_be_continued(workflow, tools):
    tools.failures["add_internal_note"] = ToolCallError("not_approved", "No", transient=False)
    _, run_id = start_run(workflow)
    decide(workflow, run_id, "approve")
    assert workflow.post(f"/api/workflows/{run_id}/continue").status_code == 409


def test_a_crash_during_the_analysis_can_be_continued(workflow, provider):
    provider.raise_error = Crash("card 4111 1111 1111 1111")
    ticket_id = open_payment_ticket(workflow)

    cut = workflow.post(f"/api/workflows/tickets/{ticket_id}").json()

    assert (cut["status"], cut["can_continue"], cut["current_step"]) == ("interrupted", True, "analysis")
    assert "4111" not in json.dumps(cut)
    [listed] = workflow.get(f"/api/tickets/{ticket_id}/history").json()["runs"]
    assert listed["status"] == "interrupted"

    provider.raise_error = None
    continued = workflow.post(f"/api/workflows/{cut['run_id']}/continue").json()
    assert continued["status"] == "awaiting_approval"
    assert continued["research_rounds"] == 1  # the search was saved and is not repeated


def test_a_crash_right_after_a_change_does_not_make_it_twice(workflow, tools):
    """The worst moment: the note is on the ticket, but the workflow did not get to save that."""
    ticket_id, run_id = start_run(workflow)
    real_call = tools.call

    def crash_after_the_note(name, arguments):
        real_call(name, arguments)
        raise Crash

    tools.call = crash_after_the_note
    cut = decide(workflow, run_id, "approve").json()
    assert (cut["status"], cut["applied"]) == ("interrupted", [])
    assert len(workflow.get(f"/api/tickets/{ticket_id}/notes").json()) == 1

    tools.call = real_call
    done = workflow.post(f"/api/workflows/{run_id}/continue").json()

    assert done["status"] == "completed"
    assert len(workflow.get(f"/api/tickets/{ticket_id}/notes").json()) == 1


def test_a_run_whose_first_step_was_never_saved_starts_again(workflow):
    ticket_id = open_payment_ticket(workflow)
    db = TestingSession()
    db.add(WorkflowRun(id="b" * 32, ticket_id=ticket_id, status="running"))
    db.commit()
    db.close()

    assert workflow.post(f"/api/workflows/{'b' * 32}/continue").json()["status"] == "awaiting_approval"


def test_only_one_request_at_a_time_can_work_on_a_run(workflow, tools):
    ticket_id, run_id = start_run(workflow)
    change_run(run_id, busy_until=later(1))  # another request is working on it

    assert decide(workflow, run_id, "approve").status_code == 409
    assert workflow.post(f"/api/workflows/{run_id}/continue").status_code == 409
    assert workflow.post(f"/api/workflows/tickets/{ticket_id}").status_code == 409
    assert workflow.post(f"/api/workflows/tickets/{ticket_id}/stream").status_code == 409
    assert tools.calls == []

    change_run(run_id, busy_until=later(-1))  # that server stopped, and its time has passed
    assert decide(workflow, run_id, "approve").json()["status"] == "completed"
    assert run_row(run_id).busy_until is None


def test_the_report_has_every_part(workflow):
    _, run_id = start_run(workflow)
    report = decide(workflow, run_id, "approve").json()["report"]

    assert report["ticket"]["subject"] == "Card payment declined"
    assert [step["done"] for step in report["task_plan"]] == [True] * 4
    assert report["sources"] == [{"title": "Payments", "filename": "troubleshooting_payments.md", "used": True}]
    assert report["likely_cause"] and report["recommended_resolution"]
    assert [a["outcome"] for a in report["actions"]] == ["done", "done"]
    assert [a["decision"] for a in report["approvals"]] == ["approve"]
    assert report["outcome"] == "completed" and report["started_at"] and report["finished_at"]
    assert "ali@example.com" not in json.dumps(report) and "Ali Khan" not in json.dumps(report)


def test_a_rejected_run_reports_that_nothing_was_tried(workflow):
    _, run_id = start_run(workflow)
    report = decide(workflow, run_id, "reject").json()["report"]
    assert [(a["outcome"], a["attempts"]) for a in report["actions"]] == [("not_attempted", 0)] * 2
    assert report["task_plan"][-1]["done"] is False


def test_customers_cannot_continue_a_run(open_client):
    headers = customer(open_client, "ali@example.com")
    assert open_client.post("/api/workflows/abc/continue", headers=headers).status_code == 403


@pytest.mark.parametrize(
    "text, hidden",
    [
        ("mail ali.khan@example.com now", "ali.khan"),
        ("Authorization: Bearer abc.def.ghi", "abc.def"),
        ("password=hunter2 was wrong", "hunter2"),
        ("postgresql://admin:pa55@localhost/db", "pa55"),
        ("key AIzaSyA1234567890abcdef", "AIzaSy"),
        ("call +92 300 1234567", "1234567"),
    ],
)
def test_secrets_and_contact_details_are_removed_from_log_text(text, hidden):
    assert hidden not in redact(text)


def test_useful_log_text_stays_readable():
    assert redact("add_internal_note on ticket 12, try 2") == "add_internal_note on ticket 12, try 2"


# ---- Report, log and approvals on their own ----

def test_the_report_and_log_have_their_own_address(workflow):
    ticket_id = open_payment_ticket(workflow)
    url = f"/api/workflows/{workflow.post(f'/api/workflows/tickets/{ticket_id}').json()['run_id']}"
    assert workflow.get(f"{url}/report").status_code == 409  # not finished

    workflow.post(f"{url}/approvals/1", json={"decision": "approve"})

    run = workflow.get(url).json()
    assert workflow.get(f"{url}/report").json() == run["report"] and run["report"]["outcome"] == "completed"
    assert workflow.get(f"{url}/events").json() == run["events"]
    assert "declined at checkout" not in workflow.get(f"{url}/events").text


def test_each_plan_is_an_approval_of_its_own(workflow):
    ticket_id = open_payment_ticket(workflow)
    url = f"/api/workflows/{workflow.post(f'/api/workflows/tickets/{ticket_id}').json()['run_id']}/approvals"

    first = workflow.get(url).json()
    assert [(a["id"], a["status"], a["decided_at"]) for a in first] == [(1, "pending", None)]
    assert [a["action"] for a in first[0]["proposed_actions"]] == ["add_internal_note", "set_status"]

    assert workflow.post(f"{url}/2", json={"decision": "approve"}).status_code == 404  # there is no second plan yet
    assert workflow.post(f"{url}/1", json={"decision": "request_changes"}).status_code == 422  # needs a note
    assert workflow.post(f"{url}/1", json={"decision": "request_changes", "note": "Shorter"}).status_code == 200
    assert workflow.post(f"{url}/1", json={"decision": "approve"}).status_code == 409  # already decided
    assert workflow.post(f"{url}/2", json={"decision": "approve"}).json()["status"] == "completed"
    assert workflow.post(f"{url}/2", json={"decision": "reject"}).status_code == 409

    done = workflow.get(url).json()
    assert [(a["id"], a["status"], a["note"]) for a in done] == [(1, "changes_requested", "Shorter"), (2, "approved", None)]
    assert done[0]["proposed_actions"] is None and len(done[1]["proposed_actions"]) == 2
    assert done[1]["reviewer_name"] == "Test Admin"


def test_the_new_addresses_follow_the_same_access_rules(open_client, provider):
    http = open_client
    make_user("boss@example.com", Role.ADMIN)
    make_user("agent@example.com", Role.SUPPORT_AGENT)
    boss, agent, buyer = sign_in(http, "boss@example.com"), sign_in(http, "agent@example.com"), customer(http, "ali@example.com")
    load_payment_guide(http, boss)
    ticket_id = open_payment_ticket(http, headers=buyer)
    app.dependency_overrides[get_ai_provider] = lambda: provider
    url = f"/api/workflows/{http.post(f'/api/workflows/tickets/{ticket_id}', headers=boss).json()['run_id']}"

    decision = {"decision": "approve"}
    for path in (f"{url}/report", f"{url}/events", f"{url}/approvals"):
        # 401 signed out, 403 for a customer (even on their own ticket), 404 for an agent without the ticket
        assert [http.get(path, headers=h).status_code for h in ({}, buyer, agent)] == [401, 403, 404], path
    assert [http.post(f"{url}/approvals/1", json=decision, headers=h).status_code for h in ({}, buyer, agent)] == [401, 403, 404]
    for path in ("/api/mcp/tools", "/api/mcp/health"):
        assert [http.get(path, headers=h).status_code for h in ({}, buyer)] == [401, 403], path
    assert http.get("/api/mcp/tools", headers=agent).status_code == 200
    assert http.get(f"{url}/approvals", headers=boss).json()[0]["status"] == "pending"


# ---- Earlier resolved tickets as evidence ----

def solved_ticket(http, answer, status="Resolved", subject="Card payment declined", **ticket):
    """A ticket that support answered and finished."""
    body = {
        "customer_name": "Zoe Miller", "customer_email": "zoe@example.com", "subject": subject,
        "description": "My card payment was declined at checkout. Write to zoe@example.com, Zoe Miller.", **ticket,
    }
    ticket_id = http.post("/api/tickets", json=body).json()["id"]
    if answer:
        assert http.post(f"/api/tickets/{ticket_id}/messages", json={"body": answer}).status_code == 201
    http.patch(f"/api/tickets/{ticket_id}", json={"status": status})
    return ticket_id


@pytest.fixture
def without_documents(client, provider, tools):
    app.dependency_overrides[get_ai_provider] = lambda: provider
    app.dependency_overrides[get_tool_client] = lambda: tools
    return client


def test_a_resolved_ticket_is_found_cited_and_shown_as_a_source(without_documents, provider):
    http = without_documents
    earlier = solved_ticket(http, "Hello Zoe, the bank blocked the card. Call 0300 1234567 to unblock it.")
    prompts = []
    real = provider.chat
    provider.chat = lambda messages, tools: prompts.append(messages[0].content) or real(messages, tools)

    run = http.post(f"/api/workflows/tickets/{open_payment_ticket(http)}").json()

    assert run["status"] == "awaiting_approval"
    assert [(s["title"], s["filename"]) for s in run["sources"]] == [(f"Resolved ticket #{earlier}", f"ticket-{earlier}")]
    assert run["analysis"]["sources_used"] == [run["sources"][0]["chunk_id"]]
    assert "the bank blocked the card" in prompts[0]
    passages = prompts[0].split("Knowledge passages:")[1]
    for private in ("Zoe", "zoe@", "Miller", "1234567"):
        assert private not in passages
    assert "0 passages, 1 resolved tickets" in run["events"][1]["detail"]


def test_documents_come_before_resolved_tickets(workflow):
    solved_ticket(workflow, "The bank blocked the card.")
    run = workflow.post(f"/api/workflows/tickets/{open_payment_ticket(workflow)}").json()
    titles = [s["title"] for s in run["sources"]]
    assert titles[0] == "Payments" and titles[-1].startswith("Resolved ticket")


@pytest.mark.parametrize(
    "ticket",
    [
        {"answer": "The bank blocked the card.", "status": "In Progress"},  # not finished
        {"answer": None},  # nobody wrote what helped
        {"answer": "Update the app.", "subject": "Parcel lost", "description": "The parcel never arrived at my home."},
        {"answer": "Look at the page.", "subject": "Card design", "description": "Which colours exist for gift boxes?"},
    ],
)
def test_other_tickets_are_not_used_as_evidence(without_documents, ticket):
    solved_ticket(without_documents, **ticket)
    run = without_documents.post(f"/api/workflows/tickets/{open_payment_ticket(without_documents)}").json()
    assert run["sources"] == [] and run["status"] == "escalated"


def test_a_ticket_is_never_evidence_for_itself(without_documents):
    ticket_id = solved_ticket(without_documents, "The bank blocked the card.")
    assert without_documents.post(f"/api/workflows/tickets/{ticket_id}").json()["sources"] == []


def test_an_internal_note_does_not_become_evidence(without_documents):
    http = without_documents
    ticket_id = solved_ticket(http, "The bank blocked the card.")
    http.post(f"/api/tickets/{ticket_id}/notes", json={"text": "Customer looks like a fraudster"})
    with TestingSession() as db:
        found = ResolvedTicketSearch(db).search("card payment declined", exclude_ticket_id=0)
    assert [t.ticket_id for t in found] == [ticket_id] and "fraudster" not in found[0].content


# ---- Shared state, routing table and the plan of tasks ----

SURE = {"likely_cause": "x", "confidence": 0.9, "recommended_resolution": "y", "sources_used": [1]}


@pytest.mark.parametrize(
    "model, data",
    [
        (AgentAnalysis, {**SURE, "confidence": 1.5}),
        (AgentAnalysis, {**SURE, "confidence": -0.1}),
        (AgentAnalysis, {**SURE, "likely_cause": ""}),
        (AgentAnalysis, {**SURE, "sources_used": ["the payment guide"]}),
        (AgentAnalysis, {"confidence": 0.9}),
        (ProposedAction, {"action": "delete_ticket", "ticket_id": 1, "value": "x", "reason": "r"}),
        (ProposedAction, {"action": "set_status", "ticket_id": "all", "value": "x", "reason": "r"}),
        (Evidence, {"chunk_id": 1, "title": "Payments"}),
    ],
)
def test_wrong_values_cannot_enter_the_shared_state(model, data):
    with pytest.raises(ValidationError):
        model.model_validate(data)


PLAN = [{"action": "set_status"}, {"action": "add_internal_note"}]


@pytest.mark.parametrize(
    "state, step, status",
    [
        ({"analysis": {**SURE, "confidence": MIN_CONFIDENCE}}, "execution", None),  # just sure enough
        ({"analysis": {**SURE, "confidence": MIN_CONFIDENCE - 0.01}}, "stop", "escalated"),
        ({"analysis": {**SURE, "escalate": True}}, "stop", "escalated"),
        ({"analysis": SURE, "decision": {"decision": "request_changes"}}, "analysis", None),
        ({"analysis": SURE, "decision": {"decision": "reject"}}, "stop", "rejected"),
        ({"analysis": SURE, "decision": {"decision": "approve"}, "proposed_actions": PLAN}, "apply", None),
        ({"analysis": SURE, "decision": {"decision": "approve"}, "proposed_actions": PLAN, "applied": [{}]}, "apply", None),
        ({"analysis": SURE, "decision": {"decision": "approve"}, "proposed_actions": PLAN, "applied": [{}, {}]}, "stop", "completed"),
        ({"analysis": SURE, "decision": {"decision": "approve"}, "proposed_actions": PLAN, "apply_error": "no"}, "stop", "failed"),
    ],
)
def test_the_supervisor_chooses_the_next_agent(state, step, status):
    result = supervise({"research_rounds": 1, "evidence": [{"chunk_id": 1}], **state})
    assert (result["next_step"], result.get("status")) == (step, status)


def test_the_task_plan_is_ticked_off_while_the_run_moves_on(workflow, provider):
    def done(run):
        return [task["done"] for task in run["task_plan"]]

    ticket_id, run_id = start_run(workflow)
    waiting = workflow.get(f"/api/workflows/{run_id}").json()
    assert [task["step"] for task in waiting["task_plan"]] == [
        "Search the knowledge base and resolved tickets",
        "Find the likely cause and a resolution",
        "Propose changes and get a decision",
        "Make the approved changes",
    ]
    assert done(waiting) == [True, True, False, False]
    assert done(decide(workflow, run_id, "approve").json()) == [True] * 4

    provider.raise_error = AIProviderError("down", retryable=False)
    assert done(workflow.post(f"/api/workflows/tickets/{ticket_id}").json()) == [True, False, False, False]


# ---- Saved progress ----

class FixedSearch:
    """Stands for the knowledge base search. Gives one prepared list of passages for each search."""

    def __init__(self, *rounds):
        self.rounds, self.queries = list(rounds), []

    def search(self, query, **options):
        self.queries.append(query)
        return SimpleNamespace(candidates=self.rounds.pop(0))


def passage(number, matched=2):
    return SimpleNamespace(
        chunk_id=number, filename=f"{number}.md", title=f"Guide {number}", content=f"text {number}",
        rerank_score=0.5, matched_terms=matched, relevant=matched > 0,
    )


def test_a_paused_run_continues_from_its_checkpoint_after_a_restart(provider):
    """The second graph stands for the restarted server. It may only finish the work, never repeat it."""
    checkpoints, config = InMemorySaver(), {"configurable": {"thread_id": "c" * 32}}
    ticket = {"run_id": "c" * 32, "ticket_id": 7, "subject": "Card declined", "description": "Help"}
    build_graph(provider, FixedSearch([passage(1)]), checkpoints, tools=None).invoke(ticket, config)

    calls = []
    tools = SimpleNamespace(call=lambda name, arguments: calls.append((name, arguments["ticket_id"])))
    restarted = build_graph(None, FixedSearch(), checkpoints, tools)  # no AI and no passages: using them would fail
    saved = restarted.get_state(config)
    assert saved.next == ("execution",) and saved.values["evidence"][0]["chunk_id"] == 1
    assert calls == []

    review = {
        "decision": "approve", "note": None, "plan_version": 1, "reviewer_id": 1,
        "reviewer_name": "Sara", "at": datetime.now(timezone.utc).isoformat(),
    }
    final = restarted.invoke(Command(resume=review), config)

    assert final["status"] == "completed" and final["approvals"] == [review]
    assert calls == [("add_internal_note", 7), ("update_ticket_status", 7)]
    assert provider.calls == 1
    # Another run has its own checkpoint.
    assert restarted.get_state({"configurable": {"thread_id": "d" * 32}}).values == {}


# ---- Research and analysis on their own ----

def test_research_keeps_the_source_of_each_passage_and_drops_unrelated_ones():
    result = make_research_agent(FixedSearch([passage(3), passage(4, matched=0)]))(
        {"ticket_id": 1, "subject": "Card", "description": "declined"}
    )
    assert result["evidence"] == [
        {"chunk_id": 3, "filename": "3.md", "title": "Guide 3", "content": "text 3", "score": 0.5}
    ]


def test_a_second_search_uses_the_words_the_analysis_asked_for_and_keeps_earlier_passages():
    search = FixedSearch([passage(1), passage(2)], [passage(2), passage(5)])
    research = make_research_agent(search)
    state = {"ticket_id": 1, "subject": "Card", "description": "declined"}
    state |= research(state)
    state["analysis"] = {**SURE, "search_again_for": "bank limits"}

    second = research(state)

    assert search.queries == ["Card declined", "bank limits"]
    assert [e["chunk_id"] for e in second["evidence"]] == [2, 5, 1]  # new ones first, none twice
    assert (second["research_rounds"], second["analysis"]) == (2, None)


def analyse(answer: str) -> dict:
    fake = SimpleNamespace(chat=lambda messages, tools: ProviderTurn(text=answer))
    evidence = [{"chunk_id": 1, "filename": "1.md", "title": "Guide", "content": "text"}]
    return make_analysis_agent(fake)({"subject": "Card", "description": "declined", "evidence": evidence})


def test_only_sources_that_were_really_found_are_kept():
    assert analyse(json.dumps({**SURE, "sources_used": [1, 999]}))["analysis"]["sources_used"] == [1]
    invented = analyse(json.dumps({**SURE, "sources_used": [999]}))["analysis"]
    assert invented["sources_used"] == [] and invented["escalate"] is True
    assert "No knowledge base passage supports this answer" in invented["uncertainty"]


def test_an_answer_inside_a_code_block_is_read():
    assert analyse(f"```json\n{json.dumps(SURE)}\n```")["analysis"]["confidence"] == 0.9


@pytest.mark.parametrize(
    "answer", ["", "[]", "null", json.dumps({**SURE, "confidence": 7}), json.dumps({"likely_cause": "x"}), '{"likely_cause": "x"']
)
def test_an_answer_in_the_wrong_form_is_a_failure_and_not_a_guess(answer):
    result = analyse(answer)
    assert "could not be read" in result["error"] and "analysis" not in result


def test_a_very_long_answer_still_fits_in_the_note(workflow, provider):
    provider.answer["recommended_resolution"] = "x" * 2000
    ticket_id, run_id = start_run(workflow)
    shown = workflow.get(f"/api/workflows/{run_id}").json()["proposed_actions"][0]["value"]
    assert len(shown) == 2000 and shown.endswith("…")

    assert decide(workflow, run_id, "approve").json()["status"] == "completed"
    assert workflow.get(f"/api/tickets/{ticket_id}/notes").json()[0]["text"] == shown  # exactly what was approved


# ---- Approval happens once, and only by the right people ----

def test_a_second_approval_never_repeats_the_changes(workflow, tools):
    ticket_id, run_id = start_run(workflow)
    real_call, during = tools.call, []

    def approve_again_meanwhile(name, arguments):
        tools.call = real_call  # so that a second approval that gets through ends, and does not start a third
        during.append(decide(workflow, run_id, "approve").status_code)
        tools.call = approve_again_meanwhile
        return real_call(name, arguments)

    tools.call = approve_again_meanwhile
    assert decide(workflow, run_id, "approve").json()["status"] == "completed"
    tools.call = real_call

    assert during == [409, 409]  # while the first approval is still being worked on
    assert decide(workflow, run_id, "approve").status_code == 409  # and afterwards
    assert [name for name, _ in tools.calls] == ["add_internal_note", "update_ticket_status"]
    assert len(workflow.get(f"/api/tickets/{ticket_id}/notes").json()) == 1


@pytest.fixture
def waiting_run(team, provider):  # noqa: F811
    """Ali's ticket, assigned to Sara, with a plan that waits for her decision."""
    load_payment_guide(team.http, team.admin)
    ticket_id = open_payment_ticket(team.http, headers=team.ali)
    assert assign(team, ticket_id, "sara").status_code == 200
    tools = InProcessTools(team.http)
    app.dependency_overrides[get_ai_provider] = lambda: provider
    app.dependency_overrides[get_tool_client] = lambda: tools
    run_id = team.http.post(f"/api/workflows/tickets/{ticket_id}", headers=team.sara).json()["run_id"]
    return SimpleNamespace(ticket_id=ticket_id, run_id=run_id, tools=tools)


def test_people_without_permission_cannot_decide_and_nothing_happens(team, service, waiting_run):  # noqa: F811
    for url in (f"/api/workflows/{waiting_run.run_id}/decision", f"/api/workflows/{waiting_run.run_id}/approvals/1"):
        for headers, code in [({}, 401), (team.ali, 403), (team.zoe, 403), (team.omar, 404), (service, 403)]:
            for decision in ("approve", "reject"):
                assert team.http.post(url, json={"decision": decision}, headers=headers).status_code == code, url

    run = team.http.get(f"/api/workflows/{waiting_run.run_id}", headers=team.sara).json()
    assert (run["status"], run["decision"], run["approvals"]) == ("awaiting_approval", None, [])
    assert waiting_run.tools.calls == []
    ticket = team.http.get(f"/api/tickets/{waiting_run.ticket_id}", headers=team.ali).json()
    assert ticket["status"] == "Open"


def test_the_tools_give_a_customer_account_no_staff_powers(team, waiting_run):  # noqa: F811
    """Even with the server's token: the support system checks the account behind every tool call."""
    tools, about = waiting_run.tools, {"ticket_id": waiting_run.ticket_id, "run_id": waiting_run.run_id}
    team.http.headers.update(team.zoe)
    try:
        for name, arguments, code in [
            ("get_ticket", {"ticket_id": waiting_run.ticket_id}, "backend_404"),  # Ali's ticket
            ("get_ticket_history", {"ticket_id": waiting_run.ticket_id}, "backend_403"),
            ("search_knowledge_base", {"query": "card"}, "backend_403"),
            ("update_ticket_status", {**about, "status": "Closed"}, "backend_403"),
            ("add_internal_note", {**about, "text": "x", "idempotency_key": "k"}, "backend_403"),
        ]:
            with pytest.raises(ToolCallError) as exc:
                tools.call(name, arguments)
            assert exc.value.code == code, name
        assert tools.call("list_tickets", {}) == []
    finally:
        del team.http.headers["Authorization"]


def test_the_customer_sees_the_new_status_but_nothing_internal(team, service, waiting_run, provider):  # noqa: F811
    secret = provider.answer["recommended_resolution"]
    team.http.headers.update(service)  # the account the tool server uses
    try:
        url = f"/api/workflows/{waiting_run.run_id}/decision"
        done = team.http.post(url, json={"decision": "approve"}, headers=team.sara).json()
    finally:
        del team.http.headers["Authorization"]
    assert done["status"] == "completed" and done["report"]["recommended_resolution"] == secret

    url = f"/api/tickets/{waiting_run.ticket_id}"
    pages = [team.http.get(path, headers=team.ali) for path in (url, "/api/tickets", f"{url}/messages")]
    assert [page.status_code for page in pages] == [200, 200, 200]
    assert pages[0].json()["status"] == "Under Review"
    for page in pages:
        for private in (secret, "AI suggestion", waiting_run.run_id, provider.answer["likely_cause"], "Payments"):
            assert private not in page.text, private
    for path in (f"{url}/notes", f"{url}/history", f"/api/workflows/{waiting_run.run_id}/report"):
        assert team.http.get(path, headers=team.ali).status_code == 403


def test_the_server_log_holds_no_secrets_when_a_tool_fails(workflow, tools, caplog):
    tools.failures["add_internal_note"] = ToolCallError(
        "backend_500", "password=hunter2 refused for ali@example.com", transient=False
    )
    _, run_id = start_run(workflow)
    with caplog.at_level("DEBUG"):
        run = decide(workflow, run_id, "approve").json()

    assert "add_internal_note try 1 failed (backend_500)" in caplog.text
    for text in (caplog.text, json.dumps(run)):
        assert "hunter2" not in text and "ali@example.com" not in text
