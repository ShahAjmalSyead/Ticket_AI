import pytest

from app.services.grounded_assist_service import NO_EVIDENCE_REPLY
from tests.helpers import ScriptedProvider, draft_json
from tests.test_phase2_api import create_ticket, load_sample, use_provider

APPROVAL = {"agent_name": "Sara", "final_response": "Please check your card details."}


@pytest.fixture
def ticket_id(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    use_provider(ScriptedProvider([draft_json()]))
    return create_ticket(client)


def draft(client, ticket_id) -> dict:
    return client.post(f"/api/tickets/{ticket_id}/assist").json()


def replies(client, ticket_id) -> list[dict]:
    return client.get(f"/api/tickets/{ticket_id}/replies").json()


def review(client, ticket_id, reply_id, action, body):
    return client.post(f"/api/tickets/{ticket_id}/replies/{reply_id}/{action}", json=body)


def test_a_new_draft_waits_for_review(client, ticket_id):
    result = draft(client, ticket_id)

    [reply] = replies(client, ticket_id)
    assert reply["id"] == result["reply_id"]
    assert reply["status"] == "pending"
    assert reply["final_response"] is None and reply["reviewed_by"] is None
    assert reply["draft"]["citations"] == result["citations"]


def test_streamed_drafts_also_wait_for_review(client, ticket_id):
    client.post(f"/api/tickets/{ticket_id}/assist/stream")

    assert [r["status"] for r in replies(client, ticket_id)] == ["pending"]


def test_approving_records_the_agent_and_edited_text_and_keeps_the_ai_draft(client, ticket_id):
    result = draft(client, ticket_id)

    response = review(client, ticket_id, result["reply_id"], "approve", APPROVAL)

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "approved"
    assert body["reviewed_by"] == "Sara" and body["reviewed_at"]
    assert body["final_response"] == "Please check your card details."
    assert body["draft"]["suggested_response"] == result["suggested_response"]


def test_rejecting_records_the_note(client, ticket_id):
    reply_id = draft(client, ticket_id)["reply_id"]

    body = review(client, ticket_id, reply_id, "reject", {"agent_name": "Sara", "note": "Wrong tone"}).json()

    assert body["status"] == "rejected"
    assert body["review_note"] == "Wrong tone"
    assert body["final_response"] is None


def test_a_draft_can_be_reviewed_only_once(client, ticket_id):
    reply_id = draft(client, ticket_id)["reply_id"]
    review(client, ticket_id, reply_id, "reject", {"agent_name": "Sara"})

    response = review(client, ticket_id, reply_id, "approve", APPROVAL)

    assert response.status_code == 409
    assert replies(client, ticket_id)[0]["status"] == "rejected"


def test_a_new_draft_replaces_the_pending_one_but_not_reviewed_ones(client, ticket_id):
    approved = draft(client, ticket_id)["reply_id"]
    review(client, ticket_id, approved, "approve", APPROVAL)
    old = draft(client, ticket_id)["reply_id"]
    draft(client, ticket_id)

    assert [r["status"] for r in replies(client, ticket_id)] == ["pending", "superseded", "approved"]
    assert review(client, ticket_id, old, "approve", APPROVAL).status_code == 409


@pytest.mark.parametrize("missing", [{"agent_name": "  "}, {"final_response": "  "}])
def test_approval_needs_a_name_and_a_reply(client, ticket_id, missing):
    reply_id = draft(client, ticket_id)["reply_id"]

    assert review(client, ticket_id, reply_id, "approve", {**APPROVAL, **missing}).status_code == 422
    assert replies(client, ticket_id)[0]["status"] == "pending"


def test_without_evidence_the_agent_must_write_the_reply(client, ticket_id):
    use_provider(ScriptedProvider([draft_json(evidence_sufficient=False, cited_sources=[])]))
    result = draft(client, ticket_id)
    assert result["status"] == "insufficient_evidence"
    assert result["escalation_recommended"] is True
    assert result["suggested_response"] == NO_EVIDENCE_REPLY

    refused = review(
        client, ticket_id, result["reply_id"], "approve", {**APPROVAL, "final_response": NO_EVIDENCE_REPLY}
    )

    assert refused.status_code == 422
    assert review(client, ticket_id, result["reply_id"], "approve", APPROVAL).status_code == 200


def test_a_reply_cannot_be_reviewed_through_another_ticket(client, ticket_id):
    reply_id = draft(client, ticket_id)["reply_id"]
    other = create_ticket(client)

    assert review(client, other, reply_id, "approve", APPROVAL).status_code == 404


def test_replies_of_a_missing_ticket_are_404(client):
    assert client.get("/api/tickets/999/replies").status_code == 404


def test_deleting_a_ticket_deletes_its_replies(client, ticket_id):
    draft(client, ticket_id)

    assert client.delete(f"/api/tickets/{ticket_id}").status_code == 204
    # SQLite reuses the freed ID, so leftover replies would show up on the new ticket.
    assert replies(client, create_ticket(client)) == []


# ---- Sending an approved reply to the customer ----

def test_an_approved_reply_reaches_the_customer_only_when_it_is_sent(client, sample_ticket):
    ticket_id = client.post("/api/tickets", json=sample_ticket).json()["id"]
    url = f"/api/tickets/{ticket_id}/messages"

    first = review(client, ticket_id, draft(client, ticket_id)["reply_id"], "approve", APPROVAL).json()
    assert first["sent_at"] is None and client.get(url).json() == []

    reply_id = draft(client, ticket_id)["reply_id"]
    sent = review(client, ticket_id, reply_id, "approve", {**APPROVAL, "send_to_customer": True}).json()
    assert sent["sent_at"] is not None
    [message] = client.get(url).json()
    assert (message["body"], message["from_staff"]) == (APPROVAL["final_response"], True)
    assert message["author_name"] == "Test Admin"  # the signed-in person, not the typed name

    # A second click must not send it twice.
    again = review(client, ticket_id, reply_id, "approve", {**APPROVAL, "send_to_customer": True})
    assert again.status_code == 409 and len(client.get(url).json()) == 1


def test_a_reply_cannot_be_sent_on_a_closed_ticket(client, sample_ticket):
    ticket_id = client.post("/api/tickets", json=sample_ticket).json()["id"]
    reply_id = draft(client, ticket_id)["reply_id"]
    client.patch(f"/api/tickets/{ticket_id}", json={"status": "Closed"})

    refused = review(client, ticket_id, reply_id, "approve", {**APPROVAL, "send_to_customer": True})

    assert refused.status_code == 409
    assert replies(client, ticket_id)[0]["status"] == "pending"
