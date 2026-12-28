import json
from pathlib import Path

import pytest

from app.api.tickets import get_ai_provider
from app.integrations.base import AIProvider, ProviderTurn
from app.core.database import get_db
from app.main import app
from app.models.trace import EvaluationRun
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.trace_repository import EvaluationRepository, TraceRepository
from app.services.evaluation_service import (
    DEFAULT_DATASET,
    REPORTS_DIR,
    faithfulness,
    load_dataset,
    run_and_store,
    token_f1,
    write_reports,
)
from app.services.grounded_assist_service import GroundedAssistService
from app.services.retrieval import HybridRetriever
from app.services.sample_knowledge import KNOWLEDGE_BASE_DIR
from app.services.evaluation_service import RAGEvaluator
from evaluation.examples import run_examples, to_markdown
from evaluation.offline import HashingEmbedder
from tests.helpers import ScriptedProvider, draft_json


class NoAnswerProvider(AIProvider):
    """Always reports that the sources do not answer the ticket."""

    name = "no-answer"
    model = "no-answer-model"

    def chat(self, messages, tools) -> ProviderTurn:
        return ProviderTurn(
            text=draft_json(evidence_sufficient=False, cited_sources=[], suggested_response="I cannot say.")
        )


class ExtractiveProvider(AIProvider):
    """A simple offline baseline: quotes the first source it was given. Used to exercise the scoring."""

    name = "extractive"
    model = "extractive-model"

    def chat(self, messages, tools) -> ProviderTurn:
        prompt = messages[0].content
        if "[S1] " not in prompt:
            return ProviderTurn(text=draft_json(evidence_sufficient=False, cited_sources=[]))
        first = prompt.split("[S1] ", 1)[1].split("\n\n", 1)[0]
        body = first.split(": ", 1)[1] if ": " in first else first
        quote = " ".join(body.split()[:25])
        return ProviderTurn(text=draft_json(suggested_response=quote, cited_sources=[1]))


def make_assist(seeded, provider) -> GroundedAssistService:
    retriever = HybridRetriever(
        KnowledgeRepository(seeded.db), seeded.vectors, HashingEmbedder(), seeded.cache, cache_ttl_seconds=300
    )
    return GroundedAssistService(retriever, provider, TraceRepository(seeded.db), top_k=4)


def make_retriever(seeded) -> HybridRetriever:
    return HybridRetriever(KnowledgeRepository(seeded.db), seeded.vectors, HashingEmbedder(), seeded.cache)


# ---- Dataset and metric functions ----

def test_dataset_is_well_formed_and_points_at_real_documents():
    name, cases = load_dataset(DEFAULT_DATASET)

    assert name
    assert len(cases) >= 12
    assert len({c.id for c in cases}) == len(cases)
    assert {c.expected_outcome for c in cases} == {"answer", "abstain", "review"}
    known_files = {p.name for p in KNOWLEDGE_BASE_DIR.glob("*.md")}
    for case in cases:
        assert set(case.expected_sources) <= known_files, case.id
        if case.expected_outcome == "answer":
            assert case.reference_answer, case.id


def test_token_f1_is_1_for_identical_and_0_for_unrelated_text():
    assert token_f1("refund in 14 days", "refund in 14 days") == pytest.approx(1.0)
    assert token_f1("cats and dogs", "refund policy") == 0.0


def test_faithfulness_drops_when_the_answer_adds_words_not_in_the_sources():
    sources = ["Refunds take 5 to 10 business days."]

    grounded = faithfulness("Refunds take 5 to 10 business days.", sources)
    invented = faithfulness("Refunds take 2 hours and include a free gift.", sources)

    assert grounded == pytest.approx(1.0)
    assert invented < grounded


# ---- Running the evaluation ----

def test_when_the_assistant_always_abstains_the_scores_match_the_expected_outcomes(seeded):
    summary, results = RAGEvaluator(make_retriever(seeded), make_assist(seeded, NoAnswerProvider())).run(
        load_dataset(DEFAULT_DATASET)[1]
    )

    assert summary["answers"]["answer_rate"] == 0.0
    assert summary["safety"]["abstention_accuracy"] == 1.0
    assert summary["safety"]["escalation_accuracy"] == 1.0
    assert summary["safety"]["unsupported_answers"] == 0
    answerable = [r for r in results if r["expected_outcome"] == "answer"]
    assert answerable and {r["label"] for r in answerable} == {"missed_answer", "weak_retrieval"}


def test_the_dataset_has_questions_that_retrieval_misses(seeded):
    _, cases = load_dataset(DEFAULT_DATASET)
    hard = [c for c in cases if c.kind == "hard_paraphrase"]
    _, results = RAGEvaluator(make_retriever(seeded), make_assist(seeded, NoAnswerProvider())).run(hard)

    assert hard and all(r["recall_at_k"] == 0.0 and r["label"] == "weak_retrieval" for r in results)


def test_declined_questions_do_not_lower_the_answer_scores(seeded):
    _, cases = load_dataset(DEFAULT_DATASET)
    evaluator = RAGEvaluator(make_retriever(seeded), make_assist(seeded, ExtractiveProvider()))
    summary, results = evaluator.run(cases)

    declined = [r for r in results if r["status"] == "insufficient_evidence"]
    assert declined and all(
        r["relevance"] is None and r["faithfulness"] is None and r["reply_preview"] is None for r in declined
    )
    scores = [r["faithfulness"] for r in results if r["status"] != "insufficient_evidence"]
    assert summary["answers"]["faithfulness"] == pytest.approx(sum(scores) / len(scores), abs=1e-4)


def test_examples_get_the_label_they_illustrate():
    scored = run_examples()

    assert {i["result"]["label"] for i in scored} == {"good", "weak_retrieval", "blocked_unsupported"}
    for item in scored:
        assert item["result"]["label"] == item["example"]["expected_label"], item["example"]["title"]
    # The saved report must match what the command produces now.
    assert (REPORTS_DIR / "examples.md").read_text(encoding="utf-8") == to_markdown(scored)


def test_stored_runs_can_be_read_back(client):
    assert client.get("/api/evaluations/runs").json() == []
    client.post(
        "/api/knowledge/documents",
        files={"file": ("faq.txt", b"Reset your password from the sign-in page.")},
        data={"title": "FAQ", "document_type": "FAQ", "category": "Account"},
    )
    app.dependency_overrides[get_ai_provider] = lambda: NoAnswerProvider()
    first = client.post("/api/evaluations/run").json()
    second = client.post("/api/evaluations/run").json()

    listed = client.get("/api/evaluations/runs").json()

    assert [r["run_id"] for r in listed] == [second["run_id"], first["run_id"]]
    assert "results" not in listed[0] and listed[0]["summary"] == second["summary"]
    assert client.get(f"/api/evaluations/runs/{first['run_id']}").json() == first
    assert client.get("/api/evaluations/runs/999").status_code == 404


def test_retrieval_metrics_are_reported_for_cases_with_expected_sources(seeded):
    _, cases = load_dataset(DEFAULT_DATASET)
    summary, results = RAGEvaluator(make_retriever(seeded), make_assist(seeded, NoAnswerProvider())).run(cases)

    with_sources = [r for r in results if r["expected_sources"]]
    assert all(r["precision_at_k"] is not None and r["recall_at_k"] is not None for r in with_sources)
    assert all(r["precision_at_k"] is None for r in results if not r["expected_sources"])
    assert 0.0 <= summary["retrieval"]["recall_at_k"] <= 1.0


def test_evaluation_is_repeatable(seeded):
    _, cases = load_dataset(DEFAULT_DATASET)
    first, _ = RAGEvaluator(make_retriever(seeded), make_assist(seeded, ExtractiveProvider())).run(cases)
    second, _ = RAGEvaluator(make_retriever(seeded), make_assist(seeded, ExtractiveProvider())).run(cases)

    assert first == second


def test_run_is_stored_and_reports_are_written(seeded, tmp_path):
    run = run_and_store(seeded.db, make_retriever(seeded), make_assist(seeded, ExtractiveProvider()))

    stored = seeded.db.query(EvaluationRun).filter(EvaluationRun.id == run["run_id"]).one()
    assert stored.case_count == len(run["results"])
    assert stored.summary["cases"] == len(run["results"])

    json_path, md_path = write_reports(run, reports_dir=tmp_path)
    assert json.loads(json_path.read_text(encoding="utf-8"))["run_id"] == run["run_id"]
    markdown = md_path.read_text(encoding="utf-8")
    assert "Precision@3" in markdown and "## Examples" in markdown


def test_a_grounded_reply_scores_as_good_when_it_matches_the_reference(seeded):
    case_reply = "Ask the customer to check the card number, expiry date and security code."
    provider = ScriptedProvider([draft_json(suggested_response=case_reply, cited_sources=[1])])
    _, cases = load_dataset(DEFAULT_DATASET)
    payment_case = [c for c in cases if c.id == "payment-declined"]
    evaluator = RAGEvaluator(make_retriever(seeded), make_assist(seeded, provider))

    _, results = evaluator.run(payment_case)

    assert results[0]["retrieved_sources"][0] == "troubleshooting_payments.md"
    assert results[0]["status"] == "answered"
    assert results[0]["label"] == "good"


def test_the_average_covers_every_run_and_leaves_failures_out(client):
    def result(id, label, status="answered", **scores):
        names = ("precision_at_k", "recall_at_k", "relevance", "faithfulness", "correctness")
        return {
            "id": id, "question": f"{id}?", "expected_outcome": "answer", "expected_sources": ["a.md"],
            "status": status, "label": label, **dict.fromkeys(names), **scores,
        }

    empty = client.get("/api/evaluations/average").json()
    assert (empty["runs"], empty["summary"]["answers"]["faithfulness"]) == (0, None)

    db = next(app.dependency_overrides[get_db]())
    repo = EvaluationRepository(db)
    # The oldest run has no context relevance, and scored a declined question as if it were an answer.
    repo.add("v1", {}, [result("one", "good", faithfulness=0.4), result("two", "missed_answer", "insufficient_evidence", faithfulness=0.0)])
    repo.add("v2", {}, [result("one", "good", faithfulness=0.8, context_relevance=0.5), result("two", "failed", "failed")])
    repo.add("v2", {}, [result("one", "failed", "failed"), result("two", "good", faithfulness=0.9)])

    average = client.get("/api/evaluations/average").json()

    assert average["runs"] == 3
    assert average["summary"]["cases"] == 6 and average["summary"]["failed"] == 2
    assert average["summary"]["answers"]["faithfulness"] == pytest.approx(0.7)  # (0.4 + 0.8 + 0.9) / 3
    assert average["summary"]["answers"]["answer_rate"] == pytest.approx(0.75)
    assert average["summary"]["retrieval"]["context_relevance"] == 0.5  # missing scores are skipped, not 0
