"""Every AI request leaves a trace that explains it, without prompts, ticket text or keys."""

import hashlib
import json
import logging

import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import OperationalError
from sqlalchemy.pool import StaticPool

from app.core.config import settings
from app.core.database import engine as app_engine
from app.core.exceptions import AIProviderError
from app.core.migrations import init_database
from app.integrations.base import AIProvider, ProviderTurn, ToolCall
from app.integrations.gemini_client import _output_tokens
from app.integrations.resilience import ResilientProvider
from app.repositories.trace_repository import TraceRepository
from app.services.evaluation_service import RAGEvaluator, load_dataset
from app.services.prompts import PROMPTS
from app.services.tracing import Trace
from tests.helpers import ScriptedProvider, draft_json
from tests.test_grounded_assist import NO_ANSWER, PAYMENT_TICKET, ask, make_assist
from tests.test_phase2_api import create_ticket, load_sample, use_provider

PRIVATE = "my card number is 4111 1111 1111 1111"


class ToolUser(AIProvider):
    """Asks for the given tool calls first, then answers."""

    name = "tooluser"
    model = "tool-model"

    def __init__(self, *calls: ToolCall):
        self.turns = [
            ProviderTurn(text=None, tool_calls=list(calls), input_tokens=100, output_tokens=10),
            ProviderTurn(text=draft_json(), input_tokens=300, output_tokens=50),
        ]

    def chat(self, messages, tools) -> ProviderTurn:
        return self.turns.pop(0)


def backup(replies) -> ScriptedProvider:
    provider = ScriptedProvider(replies)
    provider.name, provider.model = "backup", "backup-model"
    return provider


def resilient(primary, fallback=None, retries=1) -> ResilientProvider:
    return ResilientProvider(primary, fallback=fallback, max_retries=retries, sleep=lambda _: None)


def latest(client, **filters) -> dict:
    trace_id = client.get("/api/llm/traces", params=filters).json()[0]["id"]
    return client.get(f"/api/llm/traces/{trace_id}").json()


def named(trace, name) -> list[dict]:
    return [span for span in trace["spans"] if span["name"] == name]


# ---- Ticket analysis ----

def test_ticket_analysis_is_traced_with_its_tool_calls(client, monkeypatch):
    prices = {"tool-model": {"input_per_million": 1.0, "output_per_million": 10.0}}
    monkeypatch.setattr(settings, "llm_pricing_json", json.dumps(prices))
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing", "Payments")
    ticket_id = create_ticket(client)
    use_provider(ToolUser(ToolCall("search_knowledge", {"query": "card payment declined"}, id="1")))

    assert client.post(f"/api/tickets/{ticket_id}/analyze").status_code == 200

    trace = latest(client, ticket_id=ticket_id)
    assert (trace["operation"], trace["status"]) == ("analyze", "ok")
    assert trace["prompt_version"] == "ticket_analysis@v1"
    assert (trace["provider"], trace["model"]) == ("tooluser", "tool-model")
    assert (trace["input_tokens"], trace["output_tokens"]) == (400, 60)
    assert trace["estimated_cost"] == pytest.approx(0.001)  # 400/1M*1 + 60/1M*10
    assert [s["name"] for s in trace["spans"]] == ["generation", "tool", "retrieval", "rerank", "generation"]
    [passage, *_] = named(trace, "rerank")[0]["passages"]
    assert passage["filename"] == "troubleshooting_payments.md" and passage["shown_to_model"] is True


def test_a_failed_analysis_records_the_cause_and_the_model(client, fake_ai):
    ticket_id = create_ticket(client)
    fake_ai.error = AIProviderError("Fake rejected the API key.", retryable=False)

    assert client.post(f"/api/tickets/{ticket_id}/analyze").status_code == 502

    trace = latest(client, status="error")
    assert trace["ticket_id"] == ticket_id
    assert trace["model"] == "fake-model"
    assert trace["error_type"] == "AIProviderError"
    assert trace["error_message"] == "Fake rejected the API key."


def test_an_unexpected_error_is_traced_by_type_only(client, fake_ai):
    ticket_id = create_ticket(client)
    fake_ai.error = RuntimeError(PRIVATE)

    with pytest.raises(RuntimeError):
        client.post(f"/api/tickets/{ticket_id}/analyze")

    trace = latest(client, status="error")
    assert trace["error_type"] == "RuntimeError" and trace["error_message"] is None
    assert PRIVATE not in json.dumps(trace)


def test_a_trace_that_cannot_be_saved_does_not_lose_the_analysis(client, monkeypatch):
    ticket_id = create_ticket(client)

    def broken(self, record):
        raise OperationalError("insert", {}, Exception("disk full"))

    monkeypatch.setattr(TraceRepository, "add", broken)

    response = client.post(f"/api/tickets/{ticket_id}/analyze")

    assert response.status_code == 200 and response.json()["category"] == "Billing"


# ---- Grounded replies ----

def test_retrieval_and_reranking_are_recorded_with_what_became_of_each_passage(seeded):
    ask(make_assist(seeded, ScriptedProvider([draft_json(cited_sources=[1])])), PAYMENT_TICKET)

    trace = TraceRepository(seeded.db).all()[-1].spans
    retrieval, rerank, generation = trace
    assert retrieval["chunks_searched"] >= rerank["reranked"] >= retrieval["candidates"] == len(rerank["passages"])
    assert retrieval["started_ms"] <= rerank["started_ms"] <= generation["started_ms"]
    assert [p["cited"] for p in rerank["passages"]].count(True) == 1
    scores = [p["rerank_score"] for p in rerank["passages"]]
    assert scores == sorted(scores, reverse=True)


def test_a_cached_search_is_not_reported_as_reranked(seeded):
    service = make_assist(seeded, ScriptedProvider([draft_json()]))
    ask(service, PAYMENT_TICKET)
    ask(service, PAYMENT_TICKET)

    retrieval, rerank, _ = TraceRepository(seeded.db).all()[-1].spans
    assert retrieval["cache_hit"] is True
    assert (rerank["reranked"], rerank["latency_ms"]) == (0, 0.0)
    assert rerank["passages"]


def test_failed_tries_are_kept_when_the_fallback_answers(seeded):
    provider = resilient(ScriptedProvider([AIProviderError("no answer in time")]), backup([draft_json()]))

    ask(make_assist(seeded, provider), PAYMENT_TICKET)

    trace = TraceRepository(seeded.db).all()[-1]
    assert (trace.provider, trace.model, trace.status) == ("backup", "backup-model", "answered")
    failed = {"provider": "scripted", "model": "scripted-model", "error": "no answer in time"}
    assert trace.spans[-1]["failed_calls"] == [failed, failed]


def test_when_every_provider_fails_the_last_one_is_recorded(seeded):
    provider = resilient(ScriptedProvider([AIProviderError("a")]), backup([AIProviderError("b")]), retries=0)

    ask(make_assist(seeded, provider), PAYMENT_TICKET)

    trace = TraceRepository(seeded.db).all()[-1]
    assert (trace.provider, trace.status, trace.error_message) == ("backup", "error", "b")
    assert [f["error"] for f in trace.spans[-1]["failed_calls"]] == ["a", "b"]


def test_each_call_is_priced_at_the_model_that_answered_it():
    prices = {
        "scripted-model": {"input_per_million": 1.0, "output_per_million": 0},
        "backup-model": {"input_per_million": 5.0, "output_per_million": 0},
    }
    provider = resilient(ScriptedProvider(["ok", AIProviderError("down")]), backup(["ok"]), retries=0)
    trace = Trace("test", pricing=prices)

    trace.chat(provider, [], [])
    trace.chat(provider, [], [])

    assert trace.estimated_cost == pytest.approx(200 / 1e6 * 1 + 200 / 1e6 * 5)


def test_the_total_cost_is_unknown_when_one_call_has_no_price():
    prices = {"scripted-model": {"input_per_million": 1.0, "output_per_million": 0}}
    trace = Trace("test", pricing=prices)

    trace.chat(ScriptedProvider(["ok"]), [], [])
    trace.chat(backup(["ok"]), [], [])
    trace.chat(ScriptedProvider(["ok"]), [], [])

    assert trace.estimated_cost is None


def test_gemini_thinking_tokens_count_as_output():
    class Usage:
        candidates_token_count = 50
        thoughts_token_count = 200

    assert _output_tokens(Usage()) == 250
    assert _output_tokens(None) is None


# ---- Quality scores ----

def test_a_reply_is_scored_and_a_declined_question_is_not(seeded):
    ask(make_assist(seeded, ScriptedProvider([draft_json()])), PAYMENT_TICKET)
    ask(make_assist(seeded, ScriptedProvider([draft_json(evidence_sufficient=False)])), NO_ANSWER)

    answered, declined = TraceRepository(seeded.db).all()[-2:]
    assert set(answered.scores) == {"relevance", "faithfulness"}
    assert all(0 <= value <= 1 for value in answered.scores.values())
    assert declined.scores is None


def test_evaluation_scores_are_linked_to_the_trace(seeded):
    service = make_assist(seeded, ScriptedProvider([draft_json()]))
    case = next(c for c in load_dataset()[1] if c.expected_outcome == "answer")

    _, [result] = RAGEvaluator(service.retriever, service).run([case])

    trace = TraceRepository(seeded.db).get(result["trace_id"])
    assert trace.operation == "evaluation"
    for name in ("precision_at_k", "recall_at_k", "relevance", "faithfulness", "correctness", "label"):
        assert trace.scores[name] == result[name]


# ---- Prompt versions ----

def test_an_existing_prompt_version_is_never_edited():
    """If this fails you changed a prompt in place. Add a new version instead, then add it here."""
    wording = {
        f"{name}@{version}": hashlib.sha256(prompt.encode()).hexdigest()[:16]
        for name, versions in PROMPTS.items()
        for version, prompt in versions.items()
    }
    assert wording == {
        "ticket_analysis@v1": "5910a1f7d9f7d356",
        "grounded_support@v1": "4e21e59d5e0df4d7",
        "support_chat_customer@v1": "dbbfe1f62ab19a94",
        "support_chat_staff@v1": "dbf37e6574a90a8b",
    }


def test_a_recorded_prompt_version_can_be_looked_up(client):
    ticket_id = create_ticket(client)
    client.post(f"/api/tickets/{ticket_id}/analyze")

    prompts = {p["label"]: p for p in client.get("/api/llm/prompts").json()}

    used = prompts[latest(client)["prompt_version"]]
    assert used["is_active"] is True and "{description}" in used["text"]


# ---- API ----

def test_traces_are_listed_newest_first_with_filters_and_pages(client):
    first, second = create_ticket(client), create_ticket(client)
    for ticket_id in (first, second, second):
        client.post(f"/api/tickets/{ticket_id}/analyze")

    def ids(**params):
        return [t["id"] for t in client.get("/api/llm/traces", params=params).json()]

    assert ids() == [3, 2, 1]
    assert ids(ticket_id=first) == [1]
    assert ids(operation="assist") == []
    assert ids(limit=1, offset=1) == [2]
    assert client.get("/api/llm/traces?limit=0").status_code == 422
    assert client.get("/api/llm/traces/999").status_code == 404


# ---- Nothing sensitive ----

def test_traces_and_logs_never_hold_customer_text(client, caplog, monkeypatch):
    caplog.set_level(logging.DEBUG)
    ticket_id = create_ticket(client, description=PRIVATE)
    calls = [
        ToolCall("search_knowledge", {"query": PRIVATE}, id="1"),
        ToolCall("lookup_ticket", {"ticket_id": 1}, id="2"),
        ToolCall(PRIVATE, {}, id="3"),
    ]

    def broken(self, arguments):
        raise OperationalError("select", {"ticket": PRIVATE}, Exception(PRIVATE))

    monkeypatch.setattr("app.services.support_tools.SupportToolExecutor._lookup_ticket", broken)
    use_provider(ToolUser(*calls))

    assert client.post(f"/api/tickets/{ticket_id}/analyze").status_code == 200

    trace = latest(client)
    assert [s.get("error") for s in named(trace, "tool")] == [None, "OperationalError"]
    for secret in (PRIVATE, "4111", "ali@example.com", "Ali Khan"):
        assert secret not in json.dumps(trace)
        assert secret not in caplog.text


def test_database_errors_do_not_print_the_values():
    assert app_engine.hide_parameters is True


# ---- Database upgrade ----

def test_older_traces_are_kept_when_the_table_is_upgraded():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE llm_traces (id INTEGER PRIMARY KEY, operation TEXT)"))
        connection.execute(text("INSERT INTO llm_traces VALUES (1, 'assist')"))

    init_database(engine)
    init_database(engine)

    assert {"scores", "error_message"} <= {c["name"] for c in inspect(engine).get_columns("llm_traces")}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT operation, scores FROM llm_traces")).one() == ("assist", None)
