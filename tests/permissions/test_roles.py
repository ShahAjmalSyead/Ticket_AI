"""The three roles: the two login options, assigning tickets, the dashboards, and what each role is refused."""

from types import SimpleNamespace

import pytest
from sqlalchemy import create_engine, inspect, text

from app.core.config import settings
from app.core.migrations import init_database
from app.core.security import create_token, hash_password, password_stamp
from app.models.user import Role, User
from app.repositories.reply_repository import ReplyRepository
from app.repositories.user_repository import UserRepository
from app.services.auth_service import AuthService
from mcp_server.tools import SupportTools
from tests.conftest import TestingSession
from tests.mcp_helpers import AppBackend
from tests.permissions.test_access import PASSWORD, open_ticket, sign_in

PEOPLE = {
    "root": Role.ADMIN,
    "admin": Role.ADMIN,
    "sara": Role.SUPPORT_AGENT,
    "omar": Role.SUPPORT_AGENT,
    "ali": Role.CUSTOMER,
    "zoe": Role.CUSTOMER,
}
PASSWORD_HASH = hash_password(PASSWORD)  # hashing is slow on purpose, so all test accounts share one


@pytest.fixture
def team(open_client):
    """Two admins, two agents and two customers. Each name holds the request headers of that person."""
    db = TestingSession()
    try:
        users = {
            name: User(email=f"{name}@example.com", full_name=name.title(), password_hash=PASSWORD_HASH, role=role)
            for name, role in PEOPLE.items()
        }
        db.add_all(users.values())
        db.commit()
        ids = {name: user.id for name, user in users.items()}
    finally:
        db.close()
    headers = {
        name: {"Authorization": f"Bearer {create_token(user_id, settings.secret_key, 1, password_stamp(PASSWORD_HASH))}"}
        for name, user_id in ids.items()
    }
    return SimpleNamespace(http=open_client, ids=ids, **headers)


def assign(team, ticket_id, agent, by="admin"):
    agent_id = team.ids[agent] if agent else None
    return team.http.put(
        f"/api/admin/tickets/{ticket_id}/assignment", json={"agent_id": agent_id}, headers=getattr(team, by)
    )


def set_status(team, ticket_id, status, by="sara"):
    return team.http.patch(f"/api/tickets/{ticket_id}", json={"status": status}, headers=getattr(team, by))


def ticket_ids(team, person):
    return [t["id"] for t in team.http.get("/api/tickets", headers=getattr(team, person)).json()]


# ---- The two login options ----

@pytest.mark.parametrize(
    "email, portal, expected",
    [
        ("ali@example.com", "customer", 200),
        ("ali@example.com", "staff", 403),
        ("sara@example.com", "staff", 200),
        ("sara@example.com", "customer", 403),
        ("admin@example.com", "staff", 200),
        ("admin@example.com", "customer", 403),
        ("root@example.com", "staff", 200),
        ("root@example.com", "customer", 403),
    ],
)
def test_each_login_option_only_accepts_its_own_accounts(team, email, portal, expected):
    body = {"email": email, "password": PASSWORD, "portal": portal}
    response = team.http.post("/api/auth/login", json=body)
    assert response.status_code == expected
    assert ("access_token" in response.json()) == (expected == 200)


def test_a_wrong_password_does_not_reveal_what_kind_of_account_it_is(team):
    body = {"email": "admin@example.com", "password": "wrong-password", "portal": "customer"}
    response = team.http.post("/api/auth/login", json=body)
    assert (response.status_code, response.json()["detail"]) == (401, "Wrong email or password")


# ---- What each role is refused ----

ADMIN_ONLY = [
    ("GET", "/api/admin/dashboard", None),
    ("GET", "/api/admin/users", None),
    ("PATCH", "/api/admin/users/1", {"role": "admin"}),
    ("DELETE", "/api/admin/users/1", None),
    ("PUT", "/api/admin/tickets/{ticket}/assignment", {"agent_id": None}),
    ("POST", "/api/auth/staff", {"full_name": "X", "email": "x@example.com", "password": PASSWORD, "role": "admin"}),
    ("DELETE", "/api/tickets/{ticket}", None),
    ("GET", "/api/llm/configurations", None),
    ("GET", "/api/llm/metrics", None),
    ("GET", "/api/llm/pricing", None),
    ("GET", "/api/evaluations/runs", None),
]


@pytest.mark.parametrize("method, path, body", ADMIN_ONLY)
def test_admin_functions_refuse_everyone_else(team, method, path, body):
    ticket_id = open_ticket(team.http, team.ali)
    assign(team, ticket_id, "sara")
    path = path.format(ticket=ticket_id)

    assert team.http.request(method, path, json=body).status_code == 401
    # Both own or handle this ticket, and are still refused.
    for person in (team.ali, team.sara):
        assert team.http.request(method, path, json=body, headers=person).status_code == 403


def test_the_agent_area_refuses_customers_and_admins(team):
    ticket_id = open_ticket(team.http, team.ali)
    for person in (team.ali, team.admin):
        assert team.http.get("/api/agent/dashboard", headers=person).status_code == 403
        assert team.http.post(f"/api/agent/tickets/{ticket_id}/accept", headers=person).status_code == 403
    assert team.http.get("/api/agent/dashboard").status_code == 401


# Every address that works on one ticket. An agent it is not assigned to must not reach any of them.
TICKET_ROUTES = [
    ("GET", "", None),
    ("PATCH", "", {"status": "Closed"}),
    ("POST", "/escalation", {"reason": "x"}),
    ("DELETE", "/escalation", None),
    ("POST", "/analyze", None),
    ("POST", "/assist", None),
    ("POST", "/assist/stream", None),
    ("GET", "/replies", None),
    ("POST", "/replies/1/approve", {"agent_name": "Omar", "final_response": "Hi"}),
    ("POST", "/replies/1/reject", {"agent_name": "Omar"}),
    ("GET", "/notes", None),
    ("POST", "/notes", {"text": "x"}),
    ("GET", "/history", None),
    ("GET", "/messages", None),
    ("POST", "/messages", {"body": "x"}),
    ("GET", "/timeline", None),
]


@pytest.mark.parametrize("method, path, body", TICKET_ROUTES)
def test_an_agent_cannot_reach_a_ticket_assigned_to_someone_else(team, method, path, body):
    ticket_id = open_ticket(team.http, team.ali)
    assign(team, ticket_id, "sara")

    response = team.http.request(method, f"/api/tickets/{ticket_id}{path}", json=body, headers=team.omar)

    # The same answer as for a ticket that does not exist.
    assert (response.status_code, response.json()["detail"]) == (404, f"Ticket {ticket_id} not found")


def test_an_agent_cannot_use_a_workflow_or_accept_a_ticket_of_someone_else(team):
    ticket_id = open_ticket(team.http, team.ali)
    assign(team, ticket_id, "sara")
    assert team.http.post(f"/api/workflows/tickets/{ticket_id}", headers=team.omar).status_code == 404
    assert team.http.post(f"/api/agent/tickets/{ticket_id}/accept", headers=team.omar).status_code == 404


def test_another_customer_cannot_read_or_join_a_conversation(team):
    ticket_id = open_ticket(team.http, team.ali)
    assert team.http.get(f"/api/tickets/{ticket_id}/messages", headers=team.zoe).status_code == 404
    assert team.http.post(f"/api/tickets/{ticket_id}/messages", json={"body": "x"}, headers=team.zoe).status_code == 404
    assert team.http.get(f"/api/tickets/{ticket_id}/timeline", headers=team.zoe).status_code == 404


def test_agents_only_see_ai_traces_of_their_own_tickets(team):
    ticket_id = open_ticket(team.http, team.ali)
    assign(team, ticket_id, "sara")
    assert team.http.post(f"/api/tickets/{ticket_id}/analyze", headers=team.sara).status_code == 200

    [trace] = team.http.get("/api/llm/traces", headers=team.sara).json()
    assert team.http.get("/api/llm/traces", headers=team.omar).json() == []
    assert team.http.get(f"/api/llm/traces/{trace['id']}", headers=team.sara).status_code == 200
    assert team.http.get(f"/api/llm/traces/{trace['id']}", headers=team.omar).status_code == 404
    assert len(team.http.get("/api/llm/traces", headers=team.admin).json()) == 1


# ---- Assigning, accepting and finishing a ticket ----

def test_a_ticket_moves_from_the_admin_to_the_agent_to_resolved(team):
    ticket_id = open_ticket(team.http, team.ali)
    other_id = open_ticket(team.http, team.zoe)
    assert ticket_ids(team, "admin") == [ticket_id, other_id]
    assert ticket_ids(team, "sara") == []

    assigned = assign(team, ticket_id, "sara").json()
    assert assigned["assigned_to_name"] == "Sara" and assigned["accepted_at"] is None
    assert ticket_ids(team, "sara") == [ticket_id] and ticket_ids(team, "omar") == []

    accepted = team.http.post(f"/api/agent/tickets/{ticket_id}/accept", headers=team.sara).json()
    assert accepted["status"] == "In Progress" and accepted["accepted_at"]
    assert team.http.post(f"/api/agent/tickets/{ticket_id}/accept", headers=team.sara).status_code == 409

    assert set_status(team, ticket_id, "Resolved").json()["resolved_at"]
    assert set_status(team, ticket_id, "Open").json()["resolved_at"] is None  # reopened


def test_reassigning_moves_the_ticket_and_needs_a_new_acceptance(team):
    ticket_id = open_ticket(team.http, team.ali)
    assign(team, ticket_id, "sara")
    team.http.post(f"/api/agent/tickets/{ticket_id}/accept", headers=team.sara)

    assert assign(team, ticket_id, "omar").json()["accepted_at"] is None
    assert ticket_ids(team, "sara") == [] and ticket_ids(team, "omar") == [ticket_id]
    assert assign(team, ticket_id, None).json()["assigned_to_id"] is None
    assert ticket_ids(team, "omar") == []


def test_tickets_can_only_be_assigned_to_active_agents(team):
    ticket_id = open_ticket(team.http, team.ali)
    assert assign(team, ticket_id, "ali").status_code == 422
    assert assign(team, ticket_id, "admin").status_code == 422
    team.http.patch(f"/api/admin/users/{team.ids['sara']}", json={"is_active": False}, headers=team.admin)
    assert assign(team, ticket_id, "sara").status_code == 422
    assert assign(team, 999, "omar").status_code == 404


def test_a_ticket_recorded_by_an_agent_is_assigned_to_them(team):
    ticket_id = open_ticket(team.http, team.sara)
    ticket = team.http.get(f"/api/tickets/{ticket_id}", headers=team.sara).json()
    assert ticket["assigned_to_id"] == team.ids["sara"]


# ---- Conversation and history ----

def test_the_customer_and_the_agent_can_write_to_each_other(team):
    ticket_id = open_ticket(team.http, team.ali)
    assign(team, ticket_id, "sara")
    url = f"/api/tickets/{ticket_id}/messages"
    assert team.http.post(url, json={"body": " We are checking. "}, headers=team.sara).status_code == 201
    assert team.http.post(url, json={"body": "Thank you"}, headers=team.ali).status_code == 201
    assert team.http.post(url, json={"body": "   "}, headers=team.ali).status_code == 422

    for reader in (team.ali, team.sara, team.admin):
        messages = team.http.get(url, headers=reader).json()
        assert [(m["from_staff"], m["author_name"], m["body"]) for m in messages] == [
            (True, "Sara", "We are checking."),
            (False, "Ali", "Thank you"),
        ]

    set_status(team, ticket_id, "Closed")
    assert team.http.post(url, json={"body": "One more thing"}, headers=team.ali).status_code == 409


def test_customers_see_status_changes_but_no_internal_history(team):
    ticket_id = open_ticket(team.http, team.ali)
    assign(team, ticket_id, "sara")
    team.http.post(f"/api/agent/tickets/{ticket_id}/accept", headers=team.sara)
    url = f"/api/tickets/{ticket_id}/timeline"

    staff = team.http.get(url, headers=team.sara).json()
    assert [e["kind"] for e in staff] == ["created", "assigned", "accepted", "status"]
    assert staff[1]["actor_name"] == "Admin"

    seen = team.http.get(url, headers=team.ali).json()
    assert [e["kind"] for e in seen] == ["created", "status"]
    assert all("actor_name" not in e for e in seen)


def test_deleting_a_ticket_deletes_its_conversation_and_history(team):
    ticket_id = open_ticket(team.http, team.ali)
    team.http.post(f"/api/tickets/{ticket_id}/messages", json={"body": "Hello"}, headers=team.ali)
    assert team.http.delete(f"/api/tickets/{ticket_id}", headers=team.admin).status_code == 204
    # SQLite reuses the freed ID, so anything left over would show up on the new ticket.
    reused = open_ticket(team.http, team.zoe)
    assert team.http.get(f"/api/tickets/{reused}/messages", headers=team.zoe).json() == []
    assert len(team.http.get(f"/api/tickets/{reused}/timeline", headers=team.zoe).json()) == 1


# ---- Dashboards ----

def test_the_admin_dashboard_counts_all_tickets(team):
    first, second = open_ticket(team.http, team.ali), open_ticket(team.http, team.zoe)
    open_ticket(team.http, team.zoe)
    assign(team, first, "sara")
    assign(team, second, "sara")
    set_status(team, first, "Resolved")

    data = team.http.get("/api/admin/dashboard", headers=team.admin).json()

    assert (data["total"], data["active"], data["unassigned"], data["customers"]) == (3, 2, 1, 2)
    assert {s["label"]: s["count"] for s in data["by_status"] if s["count"]} == {"Open": 2, "Resolved": 1}
    assert len(data["created_per_day"]) == 14 and data["created_per_day"][-1]["count"] == 3
    assert data["average_resolution_hours"] is not None
    assert [(a["full_name"], a["assigned"]) for a in data["agents"]] == [("Omar", 0), ("Sara", 2)]
    assert data["recent_activity"][0]["detail"] == "Open → Resolved"


def test_the_agent_dashboard_only_counts_their_own_tickets(team):
    done, waiting = open_ticket(team.http, team.ali), open_ticket(team.http, team.ali)
    assign(team, done, "sara")
    assign(team, waiting, "sara")
    team.http.post(f"/api/tickets/{done}/messages", json={"body": "Fixed"}, headers=team.sara)
    set_status(team, done, "Resolved")

    data = team.http.get("/api/agent/dashboard", headers=team.sara).json()
    assert (data["assigned"], data["active"], data["waiting_acceptance"], data["finished"]) == (2, 1, 1, 1)
    assert (data["finished_last_7_days"], data["replies_sent"]) == (1, 1)

    other = team.http.get("/api/agent/dashboard", headers=team.omar).json()
    assert (other["assigned"], other["replies_sent"], other["average_resolution_hours"]) == (0, 0, None)


def overview(team, person):
    return team.http.get("/api/overview", headers=getattr(team, person)).json()


def reasons(team, person):
    return {i["ticket_id"]: i["kind"] for i in overview(team, person)["attention"]}


def add_draft(ticket_id, **draft):
    with TestingSession() as db:
        ReplyRepository(db).add_pending(ticket_id, draft)


def test_the_overview_needs_a_sign_in(team):
    assert team.http.get("/api/overview").status_code == 401


def test_the_overview_only_covers_tickets_the_person_can_open(team):
    mine, other = open_ticket(team.http, team.ali), open_ticket(team.http, team.zoe)
    assign(team, mine, "sara")
    team.http.post(f"/api/tickets/{mine}/messages", json={"body": "Hello"}, headers=team.sara)
    for ticket_id in (mine, other):
        add_draft(ticket_id, status="answered", suggested_response="Try again", confidence="high")

    assert reasons(team, "ali") == {mine: "new_message"} and reasons(team, "zoe") == {}
    assert overview(team, "ali")["answered_tickets"] == 1
    assert overview(team, "zoe")["first_response_hours"] is None
    # Customers must not learn about AI drafts.
    assert overview(team, "ali")["drafts"] == overview(team, "zoe")["drafts"] == []
    assert [d["ticket_id"] for d in overview(team, "sara")["drafts"]] == [mine]
    assert overview(team, "omar") == {
        "first_response_hours": None, "answered_tickets": 0, "attention": [], "attention_total": 0, "drafts": [],
    }
    assert {d["ticket_id"] for d in overview(team, "admin")["drafts"]} == {mine, other}


def test_the_overview_gives_the_most_important_reason_for_each_ticket(team):
    ticket_id = open_ticket(team.http, team.ali)
    url = f"/api/tickets/{ticket_id}"
    assert reasons(team, "admin") == {ticket_id: "unassigned"}
    assign(team, ticket_id, "sara")
    assert reasons(team, "sara") == {ticket_id: "waiting_acceptance"} and reasons(team, "admin") == {}
    team.http.post(f"/api/agent/tickets/{ticket_id}/accept", headers=team.sara)
    assert reasons(team, "sara") == {}
    add_draft(ticket_id, status="insufficient_evidence", suggested_response="No answer", confidence="low")
    assert reasons(team, "sara") == {} and overview(team, "sara")["drafts"][0]["has_text"] is False
    add_draft(ticket_id, status="needs_review", unverified_draft="Maybe", confidence="low")
    assert reasons(team, "sara") == {ticket_id: "draft_ready"}
    set_status(team, ticket_id, "Needs Information")
    assert reasons(team, "ali") == {ticket_id: "needs_information"}
    team.http.post(f"{url}/messages", json={"body": "Here it is"}, headers=team.ali)
    assert reasons(team, "sara") == {ticket_id: "new_message"}
    team.http.post(f"{url}/escalation", json={"reason": "Manager"}, headers=team.sara)
    assert reasons(team, "sara") == {ticket_id: "escalated"}

    set_status(team, ticket_id, "Resolved")
    assert reasons(team, "sara") == reasons(team, "ali") == {} and overview(team, "sara")["drafts"] == []
    team.http.post(f"{url}/messages", json={"body": "It is back"}, headers=team.ali)
    assert reasons(team, "sara") == {ticket_id: "new_message"}


# ---- Managing accounts ----

def test_admins_see_all_accounts_without_passwords(team):
    open_ticket(team.http, team.ali)
    accounts = team.http.get("/api/admin/users", headers=team.admin).json()
    assert len(accounts) == 6
    assert {a["email"]: a["ticket_count"] for a in accounts}["ali@example.com"] == 1
    assert not any("password" in key for a in accounts for key in a)
    agents = team.http.get("/api/admin/users?role=support_agent", headers=team.admin).json()
    assert [a["full_name"] for a in agents] == ["Omar", "Sara"]


def test_deactivating_an_agent_signs_them_out_and_frees_their_active_tickets(team):
    done, active = open_ticket(team.http, team.ali), open_ticket(team.http, team.ali)
    assign(team, done, "sara")
    assign(team, active, "sara")
    set_status(team, done, "Closed")

    response = team.http.patch(
        f"/api/admin/users/{team.ids['sara']}", json={"is_active": False}, headers=team.admin
    )

    assert response.status_code == 200 and response.json()["is_active"] is False
    assert team.http.get("/api/tickets", headers=team.sara).status_code == 401
    tickets = {t["id"]: t["assigned_to_id"] for t in team.http.get("/api/tickets", headers=team.admin).json()}
    assert tickets == {done: team.ids["sara"], active: None}


def test_a_role_change_works_at_once_on_an_existing_sign_in(team):
    url = f"/api/admin/users/{team.ids['sara']}"
    team.http.patch(url, json={"role": "customer"}, headers=team.admin)
    assert team.http.get("/api/agent/dashboard", headers=team.sara).status_code == 403


def test_admins_cannot_lock_themselves_out(team):
    url = f"/api/admin/users/{team.ids['admin']}"
    assert team.http.patch(url, json={"role": "customer"}, headers=team.admin).status_code == 409
    assert team.http.patch(url, json={"is_active": False}, headers=team.admin).status_code == 409
    assert team.http.patch(url, json={"full_name": "Boss"}, headers=team.admin).json()["full_name"] == "Boss"
    assert team.http.patch("/api/admin/users/999", json={}, headers=team.admin).status_code == 404


# ---- The MCP tool server's account ----

@pytest.fixture
def service(team):
    db = TestingSession()
    try:
        AuthService(UserRepository(db), settings.secret_key, 1).create_user(
            "mcp@example.com", "MCP", PASSWORD, Role.SUPPORT_AGENT, is_service=True
        )
    finally:
        db.close()
    return sign_in(team.http, "mcp@example.com")


def test_the_service_account_reaches_every_ticket_but_never_acts_as_a_person(team, service):
    ticket_id = open_ticket(team.http, team.ali)
    team.http.headers.update(service)
    try:
        assert SupportTools(AppBackend(team.http)).get_ticket(ticket_id)["id"] == ticket_id
    finally:
        del team.http.headers["Authorization"]
    assert team.http.patch(f"/api/tickets/{ticket_id}", json={"status": "Under Review"}, headers=service).status_code == 200
    assert team.http.post(f"/api/tickets/{ticket_id}/messages", json={"body": "x"}, headers=service).status_code == 403
    assert team.http.get("/api/agent/dashboard", headers=service).status_code == 403
    assert team.http.get("/api/admin/users", headers=service).status_code == 403


def test_the_service_account_cannot_be_assigned_or_changed(team, service):
    ticket_id = open_ticket(team.http, team.ali)
    team.ids["mcp"] = team.http.get("/api/auth/me", headers=service).json()["id"]
    assert assign(team, ticket_id, "mcp").status_code == 422
    url = f"/api/admin/users/{team.ids['mcp']}"
    assert team.http.patch(url, json={"role": "admin"}, headers=team.admin).status_code == 409


# ---- Upgrading an older database ----

def test_older_databases_get_the_new_columns_and_keep_their_rows(tmp_path):
    engine = create_engine(f"sqlite:///{tmp_path / 'old.db'}")
    with engine.begin() as db:
        db.execute(text(
            "CREATE TABLE users (id INTEGER PRIMARY KEY, email VARCHAR(255), full_name VARCHAR(100), "
            "password_hash VARCHAR(300), role VARCHAR(20), is_active BOOLEAN, created_at TIMESTAMP)"
        ))
        db.execute(text("INSERT INTO users (id, email, role, is_active) VALUES (1, 'a@example.com', 'CUSTOMER', 1)"))
    init_database(engine)
    init_database(engine)  # running it again changes nothing
    with engine.connect() as db:
        assert db.execute(text("SELECT email, is_service FROM users")).all() == [("a@example.com", 0)]
    columns = {c["name"] for c in inspect(engine).get_columns("tickets")}
    assert {"assigned_to_id", "assigned_at", "accepted_at", "resolved_at"} <= columns
    engine.dispose()
