"""Gaps found by the Phase 2 audit: uploads, blank searches, source scores, failed evaluations and AI call counts."""

import pytest

from app.api.tickets import get_ai_provider
from app.core.exceptions import AIProviderError
from app.integrations.resilience import ResilientProvider
from app.main import app
from app.schemas.assist import Citation
from app.services.evaluation_service import DEFAULT_DATASET, MAX_FAILURES_IN_A_ROW, RAGEvaluator, load_dataset
from app.services.text_extraction import extract_text
from tests.helpers import ScriptedProvider, draft_json
from tests.test_evaluation import NoAnswerProvider, make_assist, make_retriever
from tests.test_knowledge_api import upload
from tests.test_phase2_api import create_ticket, load_sample, use_provider

CASES = load_dataset(DEFAULT_DATASET)[1]


class FailingProvider(NoAnswerProvider):
    """Raises the given error on the calls whose number is listed (all calls when None)."""

    def __init__(self, error, on_calls=None):
        self.error, self.on_calls, self.calls = error, on_calls, 0

    def chat(self, messages, tools):
        self.calls += 1
        if self.on_calls is None or self.calls in self.on_calls:
            raise self.error
        return super().chat(messages, tools)


def evaluate(seeded, provider, cases=CASES):
    return RAGEvaluator(make_retriever(seeded), make_assist(seeded, provider)).run(cases)


# ---- Documents and search ----

def test_nul_characters_are_removed(client):
    """PostgreSQL refuses them, and text taken from a PDF can contain them. SQLite would accept them."""
    response = upload(client, "a\x00.txt", b"Hello\x00 world", title="My\x00 title")

    assert response.status_code == 201
    assert "\x00" not in response.json()["title"] + response.json()["filename"]
    assert extract_text("a.txt", b"Hello\x00 world") == "Hello world"


def test_every_file_type_the_page_offers_is_accepted(client):
    from tests.test_frontend import FRONTEND_DIR

    page = (FRONTEND_DIR / "documents.html").read_text(encoding="utf-8")
    offered = page.split('accept="', 1)[1].split('"', 1)[0].split(",")

    assert ".markdown" in offered
    for extension in offered:
        assert upload(client, f"a{extension}", b"Some text").status_code != 415


def test_a_title_of_only_spaces_is_refused(client):
    assert upload(client, "a.txt", b"Text", title="   ").status_code == 422


@pytest.mark.parametrize("query", ["", "   ", "\n\t"])
def test_a_blank_search_is_refused(client, query):
    assert client.post("/api/knowledge/search", json={"query": query}).status_code == 422


# ---- Assist ----

def test_citations_carry_the_relevance_score_of_their_passage(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    use_provider(ScriptedProvider([draft_json()]))

    body = client.post(f"/api/tickets/{create_ticket(client)}/assist").json()

    scores = [c["relevance_score"] for c in body["sources_considered"]]
    assert 0 < body["citations"][0]["relevance_score"] <= 1
    assert scores == sorted(scores, reverse=True)


def test_drafts_saved_before_the_score_existed_can_still_be_read():
    old = {"source_number": 1, "chunk_id": 1, "document_id": 1, "title": "T", "filename": "f", "excerpt": "e"}

    assert Citation(**old).relevance_score is None


# ---- Evaluation ----

def test_an_ai_outage_is_reported_as_failures_not_as_correct_refusals(seeded):
    provider = FailingProvider(AIProviderError("down"))
    summary, results = evaluate(seeded, provider)

    assert summary["failed"] == len(CASES) and summary["labels"] == {"failed": len(CASES)}
    assert summary["safety"]["abstention_accuracy"] is None
    assert summary["safety"]["escalation_accuracy"] is None
    assert summary["answers"]["answer_rate"] is None
    assert summary["retrieval"]["recall_at_k"] is not None  # search does not need the AI
    assert provider.calls == MAX_FAILURES_IN_A_ROW  # the rest are not sent to a service that is down
    assert "Not sent" in results[-1]["error"]


def test_an_unreadable_ai_answer_is_a_failure(seeded):
    summary, results = evaluate(seeded, ScriptedProvider(["not json"]), CASES[:1])

    assert summary["failed"] == 1
    assert "could not be read" in results[0]["error"]


def test_one_unexpected_error_does_not_lose_the_other_results(seeded):
    provider = FailingProvider(RuntimeError("private detail"), on_calls={2})
    summary, results = evaluate(seeded, provider)

    assert [r["id"] for r in results if r["label"] == "failed"] == [CASES[1].id]
    assert summary["failed"] == 1 and summary["cases"] == len(CASES)
    assert summary["safety"]["abstention_accuracy"] == 1.0
    assert "private detail" not in str(results)


def test_context_relevance_is_the_share_of_the_question_found_in_the_passages(seeded):
    summary, results = evaluate(seeded, NoAnswerProvider())
    retriever = make_retriever(seeded)

    for case, result in zip(CASES, results):
        found = retriever.search(case.question, top_k=3, use_cache=False).candidates
        assert result["context_relevance"] == pytest.approx(sum(c.coverage for c in found) / 3, abs=1e-4)
    expected = [r["context_relevance"] for r in results if r["expected_sources"]]
    assert summary["retrieval"]["context_relevance"] == pytest.approx(sum(expected) / len(expected), abs=1e-4)


def test_an_empty_knowledge_base_is_not_evaluated(client):
    provider = FailingProvider(AIProviderError("down"))
    app.dependency_overrides[get_ai_provider] = lambda: provider

    response = client.post("/api/evaluations/run")

    assert response.status_code == 409 and "Upload documents" in response.json()["detail"]
    assert provider.calls == 0
    assert client.get("/api/evaluations/runs").json() == []


# ---- Metrics ----

def test_metrics_count_every_call_to_the_ai(client):
    ticket_id = create_ticket(client)
    error = AIProviderError("down")

    def ask(primary, fallback=None):
        use_provider(ResilientProvider(primary, fallback, max_retries=1, sleep=lambda _: None))
        client.post(f"/api/tickets/{ticket_id}/assist")
        return client.get("/api/llm/metrics").json()

    assert client.get("/api/llm/metrics").json()["ai_calls"] == 0
    assert ask(ScriptedProvider([draft_json()]))["ai_calls"] == 1
    assert ask(FailingProvider(error), ScriptedProvider([draft_json()]))["ai_calls"] == 1 + 3  # 2 tries + fallback
    assert ask(FailingProvider(error))["ai_calls"] == 4 + 2  # both tries failed
    metrics = ask(ScriptedProvider(["not json", draft_json()]))
    assert metrics["ai_calls"] == 6 + 2 and metrics["requests"] == 4
    model = metrics["by_model"]["scripted/scripted-model"]
    assert model["requests"] == 3 and model["average_latency_ms"] > 0
