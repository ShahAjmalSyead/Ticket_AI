import json
from pathlib import Path

from app.api.dependencies import get_rate_limiter
from app.api.tickets import get_ai_provider
from app.main import app
from app.services.rate_limit import SlidingWindowRateLimiter
from tests.helpers import ScriptedProvider, draft_json

SAMPLES = Path(__file__).resolve().parents[1] / "knowledge_base"


def load_sample(client, filename, document_type, category, title="Sample"):
    return client.post(
        "/api/knowledge/documents",
        files={"file": (filename, (SAMPLES / filename).read_bytes(), "text/markdown")},
        data={"title": title, "document_type": document_type, "category": category},
    )


def create_ticket(client, description="I cannot process a payment. My card is declined."):
    response = client.post(
        "/api/tickets",
        json={
            "customer_name": "Ali Khan",
            "customer_email": "ali@example.com",
            "subject": "Payment problem",
            "description": description,
        },
    )
    return response.json()["id"]


def use_provider(provider):
    app.dependency_overrides[get_ai_provider] = lambda: provider


def test_assist_returns_a_grounded_reply_with_citations(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing", "Payments")
    ticket_id = create_ticket(client)
    use_provider(ScriptedProvider([draft_json(cited_sources=[1])]))

    response = client.post(f"/api/tickets/{ticket_id}/assist")

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "answered"
    assert body["citations"][0]["filename"] == "troubleshooting_payments.md"
    assert body["prompt_version"] == "grounded_support@v1"
    assert body["trace_id"] >= 1
    assert body["requires_agent_approval"] is True


def test_assist_does_not_change_the_ticket(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    ticket_id = create_ticket(client)
    use_provider(ScriptedProvider([draft_json()]))

    client.post(f"/api/tickets/{ticket_id}/assist")

    ticket = client.get(f"/api/tickets/{ticket_id}").json()
    assert ticket["suggested_response"] is None


def test_assist_for_a_missing_ticket_is_404(client):
    use_provider(ScriptedProvider([draft_json()]))

    assert client.post("/api/tickets/999/assist").status_code == 404


def test_assist_filters_are_applied(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    ticket_id = create_ticket(client)
    use_provider(ScriptedProvider([draft_json(cited_sources=[])]))

    response = client.post(
        f"/api/tickets/{ticket_id}/assist",
        json={"document_type": "FAQ"},
    )

    assert response.json()["sources_considered"] == []


def test_provider_failure_returns_200_with_a_safe_review_status(client):
    from app.core.exceptions import AIProviderError

    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    ticket_id = create_ticket(client)
    use_provider(ScriptedProvider([AIProviderError("secret detail")]))

    response = client.post(f"/api/tickets/{ticket_id}/assist")

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "needs_review"
    assert "secret detail" not in response.text


def test_stream_sends_events_and_a_final_result(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    ticket_id = create_ticket(client)
    use_provider(ScriptedProvider([draft_json(suggested_response="Check your card details.", cited_sources=[1])]))

    response = client.post(f"/api/tickets/{ticket_id}/assist/stream")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = []
    for block in response.text.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.split("\n"))
        events.append((lines["event"], json.loads(lines["data"])))
    names = [name for name, _ in events]
    assert names[:3] == ["progress", "progress", "status"] and names[-1] == "done"
    assert [data["step"] for name, data in events if name == "progress"] == ["searching", "drafting"]
    streamed = "".join(data["text"] for name, data in events if name == "token")
    assert streamed.strip() == "Check your card details."


def test_knowledge_search_endpoint_returns_ranked_sources(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing", "Payments")
    load_sample(client, "faq_orders_and_accounts.md", "FAQ", "Account", "Account FAQ")

    response = client.post("/api/knowledge/search", json={"query": "how do I reset my password", "top_k": 2})

    body = response.json()
    assert response.status_code == 200
    assert body["results"][0]["filename"] == "faq_orders_and_accounts.md"
    assert body["results"][0]["excerpt"]
    assert body["rewritten_query"]


def test_knowledge_search_rejects_empty_queries(client):
    assert client.post("/api/knowledge/search", json={"query": ""}).status_code == 422


def test_deleting_a_document_removes_it_from_search(client):
    created = load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing").json()
    client.post("/api/knowledge/search", json={"query": "card declined"})

    client.delete(f"/api/knowledge/documents/{created['id']}")
    results = client.post("/api/knowledge/search", json={"query": "card declined"}).json()["results"]

    assert results == []


def test_metrics_summarise_recorded_requests(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    ticket_id = create_ticket(client)
    use_provider(ScriptedProvider([draft_json()], input_tokens=50, output_tokens=20))
    client.post(f"/api/tickets/{ticket_id}/assist")

    metrics = client.get("/api/llm/metrics").json()

    assert metrics["requests"] == 1
    assert metrics["errors"] == 0
    assert metrics["input_tokens"] == 50 and metrics["output_tokens"] == 20
    assert metrics["by_prompt_version"] == {"grounded_support@v1": 1}
    assert metrics["by_status"] == {"answered": 1}
    assert metrics["estimated_cost"] is None  # no pricing configured
    assert "scripted/scripted-model" in metrics["by_model"]


def test_metrics_never_contain_the_ticket_text_or_keys(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    ticket_id = create_ticket(client, description="Secret ticket text about my account 4242")
    use_provider(ScriptedProvider([draft_json()]))
    client.post(f"/api/tickets/{ticket_id}/assist")

    text = client.get("/api/llm/metrics").text

    assert "Secret ticket text" not in text


def test_assist_is_rate_limited_per_client(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    ticket_id = create_ticket(client)
    use_provider(ScriptedProvider([draft_json()]))
    limiter = SlidingWindowRateLimiter(limit=1)  # one instance, so the count carries over
    app.dependency_overrides[get_rate_limiter] = lambda: limiter

    first = client.post(f"/api/tickets/{ticket_id}/assist")
    second = client.post(f"/api/tickets/{ticket_id}/assist")

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.headers["retry-after"]


def test_evaluation_run_endpoint_stores_a_run(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    use_provider(ScriptedProvider([draft_json(evidence_sufficient=False, cited_sources=[])]))

    response = client.post("/api/evaluations/run")

    body = response.json()
    assert response.status_code == 200
    assert body["run_id"] >= 1
    assert body["summary"]["cases"] == len(body["results"])
