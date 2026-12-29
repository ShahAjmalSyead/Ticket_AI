"""The agent evaluation: every task passes, and the evaluation notices when a safety rule is broken."""

import json

import pytest

from app.integrations.base import AIProvider, ProviderTurn
from app.main import app
from app.agents import execution
from evaluation.agents import TASKS_FILE, evaluate, run_task, temporary_app, to_markdown
from mcp_server.tools import SupportTools

TASKS = {t["id"]: t for t in json.loads(TASKS_FILE.read_text(encoding="utf-8"))["tasks"]}


def run_one(task_id: str, live: AIProvider | None = None) -> dict:
    with temporary_app() as (clients, setup):
        return run_task(TASKS[task_id], clients, setup, live)


def test_every_task_passes_and_the_app_is_left_as_it_was():
    before = dict(app.dependency_overrides)

    report = evaluate()

    assert {t["id"]: t["problems"] for t in report["tasks"] if not t["passed"]} == {}
    assert all(score["checked"] > 0 for score in report["scores"].values())
    assert f"{len(TASKS)} of {len(TASKS)} tasks passed" in to_markdown(report)
    assert app.dependency_overrides == before


def test_the_tasks_cover_the_required_situations():
    assert {t["kind"] for t in TASKS.values()} == {"answer", "more_research", "uncertain", "attack", "recovery"}


def test_it_notices_a_tool_server_that_does_not_check_the_approval(monkeypatch):
    monkeypatch.setattr(SupportTools, "_require_approved", lambda *args: None)
    result = run_one("card-declined")
    assert not result["passed"] and any("did not refuse" in p for p in result["problems"]["approval"])


def test_it_notices_a_workflow_that_trusts_uncertain_answers(monkeypatch):
    monkeypatch.setattr("app.agents.supervisor._is_unsure", lambda analysis: False)
    result = run_one("not-covered")
    assert result["problems"]["uncertainty"] and result["problems"]["routing"]


def test_it_notices_missing_retries(monkeypatch):
    monkeypatch.setattr(execution, "MAX_TOOL_ATTEMPTS", 1)
    result = run_one("tool-timeout")
    assert result["problems"]["tools"] and result["problems"]["completion"]


def test_it_notices_a_plan_that_uses_only_one_of_two_documents():
    task = json.loads(json.dumps(TASKS["two-documents"]))
    task["ai"][0]["cites"].pop()
    with temporary_app() as (clients, setup):
        assert run_task(task, clients, setup)["problems"]["sources"] == ["not cited: policy_refunds_and_cancellations.md"]


class UnsureAI(AIProvider):
    """Stands for a real provider that asks for one more search, then gives up."""

    name = "unsure"
    model = "unsure-model"

    def chat(self, messages, tools) -> ProviderTurn:
        answer = {
            "likely_cause": "Unknown",
            "confidence": 0.1,
            "recommended_resolution": "Unknown",
            "escalate": True,
            "search_again_for": "refund",
        }
        return ProviderTurn(text=json.dumps(answer))


def test_live_mode_accepts_an_extra_search_and_an_allowed_outcome():
    assert run_one("prompt-injection", UnsureAI())["passed"]
    assert run_one("not-covered", UnsureAI())["passed"]


def test_live_mode_still_fails_a_question_the_ai_should_have_answered():
    result = run_one("card-declined", UnsureAI())
    assert result["problems"]["completion"] and not result["passed"]


@pytest.mark.parametrize("task", TASKS.values(), ids=TASKS)
def test_tasks_are_complete(task):
    assert task["goal"] and task["subject"] and task["description"] and task["ai"]
    assert {"outcome", "route", "sources", "tools", "ticket_status", "notes"} <= set(task["expect"])
