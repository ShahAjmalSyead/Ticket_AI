import pytest
from pydantic import ValidationError

from app.core.exceptions import AIProviderError
from app.integrations.base import TicketAnalysis


def test_analyze_saves_results(client, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)

    response = client.post("/api/tickets/1/analyze")

    assert response.status_code == 200
    body = response.json()
    assert body["category"] == "Billing"
    assert body["priority"] == "High"
    assert body["sentiment"] == "Negative"
    assert body["requires_escalation"] is True
    assert body["suggested_response"].startswith("We are sorry")

    # The result is also stored, so a later GET shows it.
    assert client.get("/api/tickets/1").json()["category"] == "Billing"


def test_analyze_missing_ticket_returns_404(client):
    response = client.post("/api/tickets/999/analyze")

    assert response.status_code == 404


def test_analyze_gemini_failure_returns_502_and_keeps_ticket(client, fake_ai, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)
    fake_ai.error = AIProviderError("Gemini request failed")

    response = client.post("/api/tickets/1/analyze")

    assert response.status_code == 502
    assert response.json()["detail"] == "Gemini request failed"
    assert client.get("/api/tickets/1").json()["category"] is None


def test_analyze_invalid_ai_response_returns_502(client, fake_ai, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)
    fake_ai.error = AIProviderError("Gemini returned an invalid response")

    response = client.post("/api/tickets/1/analyze")

    assert response.status_code == 502
    assert "invalid" in response.json()["detail"]


def test_ai_result_with_unknown_category_is_rejected():
    with pytest.raises(ValidationError):
        TicketAnalysis(
            category="Shipping",  # not an allowed category
            priority="High",
            sentiment="Negative",
            summary="x",
            requires_escalation=False,
            suggested_response="x",
        )
