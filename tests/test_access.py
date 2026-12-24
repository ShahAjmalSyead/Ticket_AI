"""Who can do what: sign-up, sign-in, tokens, customer isolation and staff-only actions."""

import pytest

from app.core.config import settings
from app.core.security import create_token, hash_password, verify_password
from app.models.user import Role, User
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from tests.conftest import TestingSession

PASSWORD = "correct-horse-battery"


def make_user(email: str, role: Role, name: str = "Test User") -> None:
    """Put an account straight into the test database (sign-up only ever makes customers)."""
    db = TestingSession()
    try:
        AuthService(UserRepository(db), settings.secret_key, 1).create_user(email, name, PASSWORD, role)
    finally:
        db.close()


def sign_in(client, email: str) -> dict:
    response = client.post("/api/auth/login", json={"email": email, "password": PASSWORD})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def customer(client, email: str) -> dict:
    make_user(email, Role.CUSTOMER, name=email.split("@")[0])
    return sign_in(client, email)


def open_ticket(client, headers: dict, subject: str = "Double charge") -> int:
    response = client.post(
        "/api/tickets",
        json={
            "customer_name": "Ignored Name",
            "customer_email": "ignored@example.com",
            "subject": subject,
            "description": "I was charged twice for my order.",
        },
        headers=headers,
    )
    assert response.status_code == 201, response.text
    return response.json()["id"]


# ---- Passwords and tokens ----

def test_passwords_are_hashed_and_checked():
    stored = hash_password(PASSWORD)
    assert PASSWORD not in stored
    assert verify_password(PASSWORD, stored)
    assert not verify_password("wrong-password", stored)
    assert not verify_password(PASSWORD, "not-a-hash")


def test_a_token_expires_and_cannot_be_changed(open_client):
    from app.core.security import read_token

    token = create_token(5, settings.secret_key, hours=1)
    assert read_token(token, settings.secret_key) == 5
    assert read_token(token, "another-secret") is None
    assert read_token(create_token(5, settings.secret_key, hours=-1), settings.secret_key) is None
    payload, signature = token.split(".")
    forged = payload[:5] + ("A" if payload[5] != "A" else "B") + payload[6:] + "." + signature
    assert read_token(forged, settings.secret_key) is None


# ---- Sign-up and sign-in ----

def test_sign_up_creates_a_customer_account(open_client):
    response = open_client.post(
        "/api/auth/register",
        json={"full_name": "Ali Khan", "email": "Ali@Example.com", "password": PASSWORD},
    )
    assert response.status_code == 201
    body = response.json()
    assert body["role"] == "customer" and body["email"] == "ali@example.com"
    assert "password" not in body and "password_hash" not in body


def test_sign_up_with_a_taken_email_is_refused(open_client):
    payload = {"full_name": "Ali", "email": "ali@example.com", "password": PASSWORD}
    assert open_client.post("/api/auth/register", json=payload).status_code == 201
    assert open_client.post("/api/auth/register", json=payload).status_code == 409


def test_sign_up_refuses_a_short_password(open_client):
    response = open_client.post(
        "/api/auth/register", json={"full_name": "Ali", "email": "ali@example.com", "password": "short"}
    )
    assert response.status_code == 422


def test_sign_up_cannot_choose_a_staff_role(open_client):
    response = open_client.post(
        "/api/auth/register",
        json={"full_name": "Ali", "email": "ali@example.com", "password": PASSWORD, "role": "admin"},
    )
    assert response.status_code == 201
    assert response.json()["role"] == "customer"


def test_wrong_password_and_unknown_email_get_the_same_answer(open_client):
    customer(open_client, "ali@example.com")
    wrong_password = open_client.post("/api/auth/login", json={"email": "ali@example.com", "password": "nope-nope"})
    unknown_email = open_client.post("/api/auth/login", json={"email": "who@example.com", "password": "nope-nope"})
    assert wrong_password.status_code == unknown_email.status_code == 401
    assert wrong_password.json() == unknown_email.json()


def test_me_needs_a_valid_sign_in(open_client):
    assert open_client.get("/api/auth/me").status_code == 401
    assert open_client.get("/api/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401
    headers = customer(open_client, "ali@example.com")
    response = open_client.get("/api/auth/me", headers=headers)
    assert response.status_code == 200 and response.json()["role"] == "customer"


def test_a_deactivated_account_is_signed_out(open_client):
    headers = customer(open_client, "ali@example.com")
    db = TestingSession()
    try:
        db.query(User).filter(User.email == "ali@example.com").update({"is_active": False})
        db.commit()
    finally:
        db.close()
    assert open_client.get("/api/auth/me", headers=headers).status_code == 401


# ---- Customers only see their own tickets ----

def test_customers_only_see_their_own_tickets(open_client):
    ali = customer(open_client, "ali@example.com")
    sara = customer(open_client, "sara@example.com")
    ali_ticket = open_ticket(open_client, ali)
    sara_ticket = open_ticket(open_client, sara, subject="Refund")

    listed = open_client.get("/api/tickets", headers=ali).json()
    assert [t["id"] for t in listed] == [ali_ticket]
    assert open_client.get(f"/api/tickets/{sara_ticket}", headers=ali).status_code == 404
    assert open_client.get(f"/api/tickets/{ali_ticket}", headers=ali).status_code == 200


def test_a_customer_ticket_uses_the_account_name_and_email(open_client):
    headers = customer(open_client, "ali@example.com")
    ticket = open_client.post(
        "/api/tickets",
        json={"customer_name": "Someone Else", "customer_email": "other@example.com", "subject": "Hi", "description": "Help"},
        headers=headers,
    ).json()
    assert ticket["customer_email"] == "ali@example.com"
    assert ticket["customer_name"] == "ali"


def test_a_customer_can_send_only_subject_and_description(open_client):
    headers = customer(open_client, "ali@example.com")
    response = open_client.post(
        "/api/tickets", json={"subject": "Login", "description": "Cannot sign in"}, headers=headers
    )
    assert response.status_code == 201
    ticket = response.json()
    assert ticket["customer_email"] == "ali@example.com"
    assert ticket["customer_name"] == "ali"
    # The ticket belongs to this account, so the customer can see it and nobody else can.
    assert [t["id"] for t in open_client.get("/api/tickets", headers=headers).json()] == [ticket["id"]]


def test_a_customer_email_in_the_request_is_ignored_even_if_invalid(open_client):
    headers = customer(open_client, "ali@example.com")
    response = open_client.post(
        "/api/tickets",
        json={"customer_email": "not-an-email", "subject": "Hi", "description": "Help"},
        headers=headers,
    )
    assert response.status_code == 201
    assert response.json()["customer_email"] == "ali@example.com"


def test_staff_must_give_the_customers_name_and_email(client):
    response = client.post("/api/tickets", json={"subject": "Hi", "description": "Help"})
    assert response.status_code == 422


def test_an_expired_sign_in_cannot_open_a_ticket(open_client):
    headers = customer(open_client, "ali@example.com")
    user_id = open_client.get("/api/auth/me", headers=headers).json()["id"]
    expired = {"Authorization": f"Bearer {create_token(user_id, settings.secret_key, hours=-1)}"}
    response = open_client.post(
        "/api/tickets", json={"subject": "Hi", "description": "Help"}, headers=expired
    )
    assert response.status_code == 401


def test_customers_do_not_see_internal_fields(open_client, fake_ai):
    headers = customer(open_client, "ali@example.com")
    ticket_id = open_ticket(open_client, headers)
    make_user("agent@example.com", Role.SUPPORT_AGENT)
    # Staff run the AI analysis, which fills in the internal fields.
    assert open_client.post(f"/api/tickets/{ticket_id}/analyze", headers=sign_in(open_client, "agent@example.com")).status_code == 200

    seen = open_client.get(f"/api/tickets/{ticket_id}", headers=headers).json()
    for internal in ("category", "priority", "summary", "suggested_response", "requires_escalation", "escalation_reason"):
        assert internal not in seen


def test_customers_cannot_use_staff_actions(open_client):
    headers = customer(open_client, "ali@example.com")
    ticket_id = open_ticket(open_client, headers)
    assert open_client.patch(f"/api/tickets/{ticket_id}", json={"status": "Closed"}, headers=headers).status_code == 403
    assert open_client.delete(f"/api/tickets/{ticket_id}", headers=headers).status_code == 403
    assert open_client.post(f"/api/tickets/{ticket_id}/analyze", headers=headers).status_code == 403
    assert open_client.post(f"/api/tickets/{ticket_id}/assist", headers=headers).status_code == 403
    assert open_client.post(f"/api/tickets/{ticket_id}/escalation", json={"reason": "x"}, headers=headers).status_code == 403


def test_anonymous_callers_cannot_read_tickets(open_client):
    headers = customer(open_client, "ali@example.com")
    ticket_id = open_ticket(open_client, headers)
    assert open_client.get("/api/tickets").status_code == 401
    assert open_client.get(f"/api/tickets/{ticket_id}").status_code == 401


# ---- Staff ----

def test_support_agents_see_every_ticket_and_can_analyze(open_client):
    ali_ticket = open_ticket(open_client, customer(open_client, "ali@example.com"))
    make_user("agent@example.com", Role.SUPPORT_AGENT)
    agent = sign_in(open_client, "agent@example.com")

    assert [t["id"] for t in open_client.get("/api/tickets", headers=agent).json()] == [ali_ticket]
    assert open_client.get(f"/api/tickets/{ali_ticket}", headers=agent).json()["customer_email"] == "ali@example.com"
    assert open_client.post(f"/api/tickets/{ali_ticket}/analyze", headers=agent).status_code == 200


def test_only_admins_can_create_staff_accounts(open_client):
    make_user("agent@example.com", Role.SUPPORT_AGENT)
    agent = sign_in(open_client, "agent@example.com")
    body = {"full_name": "New Agent", "email": "new@example.com", "password": PASSWORD, "role": "support_agent"}
    assert open_client.post("/api/auth/staff", json=body, headers=agent).status_code == 403

    make_user("admin@example.com", Role.ADMIN)
    admin = sign_in(open_client, "admin@example.com")
    response = open_client.post("/api/auth/staff", json=body, headers=admin)
    assert response.status_code == 201 and response.json()["role"] == "support_agent"


@pytest.mark.parametrize(
    "path",
    ["/api/knowledge/documents", "/api/llm/traces", "/api/llm/metrics", "/api/evaluations/average", "/api/llm/pricing"],
)
def test_internal_areas_need_a_staff_sign_in(open_client, path):
    assert open_client.get(path).status_code == 401
    assert open_client.get(path, headers=customer(open_client, "ali@example.com")).status_code == 403


def test_saved_ai_providers_and_keys_are_admin_only(open_client):
    make_user("agent@example.com", Role.SUPPORT_AGENT)
    make_user("admin@example.com", Role.ADMIN)
    agent = sign_in(open_client, "agent@example.com")
    admin = sign_in(open_client, "admin@example.com")

    assert open_client.get("/api/llm/configurations", headers=agent).status_code == 403
    assert open_client.get("/api/llm/configurations", headers=admin).status_code == 200


def test_replies_and_knowledge_are_staff_only(open_client):
    ali = customer(open_client, "ali@example.com")
    ticket_id = open_ticket(open_client, ali)
    assert open_client.get(f"/api/tickets/{ticket_id}/replies", headers=ali).status_code == 403
    assert open_client.get(f"/api/tickets/{ticket_id}/replies").status_code == 401
