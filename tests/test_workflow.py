"""The agent workflow: routing, research retries, approval pauses, decisions and failure handling.

The AI is replaced by a fake that reads the passage numbers from its prompt, so an answer can cite
real passages without the test knowing their IDs in advance.
"""

import json
import re
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.tickets import get_ai_provider
from app.api.workflows import get_tool_client
from app.core.exceptions import AIProviderError
from app.core.redaction import redact
from app.integrations.base import AIProvider, ProviderTurn
from app.integrations.resilience import ResilientProvider
from app.main import app
from app.models.user import Role
from app.models.workflow import WorkflowRun
from app.workflows.agents import make_apply_agent
from app.workflows.mcp_client import ToolCallError
from app.workflows.routing import MAX_PLAN_CHANGES, MAX_RESEARCH_ROUNDS, supervise
from support_mcp.catalog import BY_NAME
from tests.conftest import TestingSession
from tests.mcp_helpers import InProcessTools
from tests.test_access import make_user, sign_in, customer

SAMPLES = Path(__file__).resolve().parent.parent / "knowledge_base"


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


def test_checkpoint_storage_is_prepared_at_startup_not_during_a_request(monkeypatch):
    """On PostgreSQL, preparing it inside a request waits for that request's own transaction, forever."""
    prepared = []
    monkeypatch.setattr("app.main.init_database", lambda engine: None)
    monkeypatch.setattr("app.main.get_checkpointer", lambda: prepared.append(True))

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
