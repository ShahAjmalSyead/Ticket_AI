"""The agent workflow: routing, research retries, approval pauses, decisions and failure handling.

The AI is replaced by a fake that reads the passage numbers from its prompt, so an answer can cite
real passages without the test knowing their IDs in advance.
"""

import json
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.api.tickets import get_ai_provider
from app.api.workflows import get_tool_client
from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ProviderTurn
from app.main import app
from app.models.user import Role
from app.workflows.agents import make_apply_agent
from app.workflows.mcp_client import ToolCallError
from app.workflows.routing import MAX_RESEARCH_ROUNDS, supervise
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
