import json

import pytest

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.trace_repository import TraceRepository
from app.services.grounded_assist_service import GroundedAssistService
from app.services.retrieval import HybridRetriever
from evaluation.offline import HashingEmbedder
from tests.helpers import ScriptedProvider, draft_json

PAYMENT_TICKET = (
    "Payment problem",
    "I cannot process a payment. My card is declined every time.",
)
DOUBLE_CHARGE = (
    "Charged twice",
    "I was charged twice and I want my money back. What is the process?",
)
NO_ANSWER = ("Flights", "Do you give free flights to Paris with every order?")


def make_assist(seeded, provider: AIProvider, pricing=None) -> GroundedAssistService:
    retriever = HybridRetriever(
        KnowledgeRepository(seeded.db), seeded.vectors, HashingEmbedder(), seeded.cache, cache_ttl_seconds=300
    )
    return GroundedAssistService(
        retriever,
        provider,
        TraceRepository(seeded.db),
        top_k=4,
        pricing=pricing,
    )


def ask(service, ticket):
    subject, description = ticket
    return service.assist(ticket_id=1, subject=subject, description=description)


def test_answer_with_citations_is_verified(seeded):
    provider = ScriptedProvider([draft_json(cited_sources=[1])])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "answered"
    assert response.suggested_response
    assert response.unverified_draft is None
    assert response.review_reasons == []
    assert response.citations[0].filename == "troubleshooting_payments.md"
    assert response.requires_agent_approval is True


def test_multiple_sources_are_both_cited(seeded):
    # Retrieval should find the duplicate-charge guide and the refund policy.
    sources = ask(make_assist(seeded, ScriptedProvider([draft_json()])), DOUBLE_CHARGE).sources_considered
    files = {c.filename for c in sources}
    assert {"troubleshooting_payments.md", "policy_refunds_and_cancellations.md"} <= files

    provider = ScriptedProvider([draft_json(cited_sources=[1, 2])])
    response = ask(make_assist(seeded, provider), DOUBLE_CHARGE)

    assert response.status == "answered"
    assert len(response.citations) == 2
    assert {c.filename for c in response.citations} == {
        "troubleshooting_payments.md",
        "policy_refunds_and_cancellations.md",
    }


def test_no_relevant_knowledge_abstains_and_does_not_invent_an_answer(seeded):
    # A realistic reply when the sources hold no answer: the model says so and cites nothing.
    provider = ScriptedProvider(
        [draft_json(suggested_response="Yes, we do!", cited_sources=[], evidence_sufficient=False)]
    )

    response = ask(make_assist(seeded, provider), NO_ANSWER)

    assert response.status == "insufficient_evidence"
    assert response.suggested_response is not None and "could not find a confident answer" in response.suggested_response
    assert "Yes, we do" not in response.suggested_response
    assert response.escalation_recommended is True
    assert response.citations == []
    # The model did read the sources, and its "no answer" verdict is what blocked the draft.
    assert len(provider.calls) == 1


def test_conflicting_sources_are_flagged_not_chosen(seeded):
    provider = ScriptedProvider([draft_json(conflicting_information=True, cited_sources=[1])])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "needs_review"
    assert response.suggested_response is None
    assert response.unverified_draft is not None
    assert "The retrieved sources disagree with each other." in response.review_reasons
    assert response.escalation_recommended is True


def test_invented_citation_is_rejected(seeded):
    provider = ScriptedProvider([draft_json(cited_sources=[1, 99])])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "needs_review"
    assert "The reply cites sources that were not retrieved." in response.review_reasons


def test_reply_without_citations_is_not_verified(seeded):
    provider = ScriptedProvider([draft_json(cited_sources=[])])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "needs_review"
    assert "The reply does not cite any retrieved source." in response.review_reasons


def test_low_confidence_is_not_verified(seeded):
    provider = ScriptedProvider([draft_json(confidence="low")])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "needs_review"
    assert response.suggested_response is None


def test_malformed_output_is_retried_once_and_then_accepted(seeded):
    provider = ScriptedProvider(["this is not json", draft_json()])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "answered"
    assert len(provider.calls) == 2
    retry_message = provider.calls[1][-1].content
    assert "not valid JSON" in retry_message


def test_missing_required_fields_are_detected(seeded):
    incomplete = json.dumps({"category": "Billing", "suggested_response": "Hi"})
    provider = ScriptedProvider([incomplete, incomplete])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "needs_review"
    assert response.suggested_response is None
    assert response.unverified_draft is None
    assert "could not be read as a valid answer" in response.review_reasons[0]


def test_provider_failure_returns_a_safe_error_without_leaking_details(seeded):
    provider = ScriptedProvider([AIProviderError("Gemini request failed")])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "needs_review"
    assert response.suggested_response is None
    assert "unavailable" in response.review_reasons[0]
    trace = TraceRepository(seeded.db).all()[-1]
    assert trace.status == "error"
    assert trace.error_type == "AIProviderError"


def test_trace_records_model_prompt_version_tokens_and_cost(seeded):
    pricing = {"scripted-model": {"input_per_million": 1.0, "output_per_million": 2.0}}
    provider = ScriptedProvider([draft_json()], input_tokens=1000, output_tokens=500)

    response = ask(make_assist(seeded, provider, pricing=pricing), PAYMENT_TICKET)

    trace = TraceRepository(seeded.db).all()[-1]
    assert response.trace_id == trace.id
    assert trace.provider == "scripted"
    assert trace.model == "scripted-model"
    assert trace.prompt_version == "grounded_support@v1"
    assert trace.input_tokens == 1000 and trace.output_tokens == 500
    assert trace.estimated_cost == pytest.approx(0.002)  # 1000/1M*1 + 500/1M*2
    span_names = [span["name"] for span in trace.spans]
    assert span_names == ["retrieval", "rerank", "generation"]


def test_trace_does_not_store_the_ticket_text_or_the_prompt(seeded):
    secret_text = "my private account number is 12345"
    provider = ScriptedProvider([draft_json()])

    make_assist(seeded, provider).assist(1, "Private", secret_text)

    stored = json.dumps([t.spans for t in TraceRepository(seeded.db).all()])
    assert secret_text not in stored
    assert "Sources:" not in stored
