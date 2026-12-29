"""Creating, editing and deleting accounts, and that only admins may do it."""

import builtins

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.models.user import Role, User
from scripts import create_staff
from tests.conftest import TestingSession, test_engine
from tests.permissions.test_access import PASSWORD, open_ticket
from tests.permissions.test_roles import assign, team, ticket_ids  # noqa: F401  (team is a fixture)

NEW_PASSWORD = "another-good-password"


def create(team, by, role="support_agent", **extra):  # noqa: F811
    body = {"full_name": "Nina New", "email": "nina@example.com", "password": PASSWORD, "role": role, **extra}
    return team.http.post("/api/auth/staff", json=body, headers=getattr(team, by))


def patch(team, by, whom, **changes):  # noqa: F811
    return team.http.patch(f"/api/admin/users/{team.ids[whom]}", json=changes, headers=getattr(team, by))


def delete(team, by, whom):  # noqa: F811
    return team.http.delete(f"/api/admin/users/{team.ids[whom]}", headers=getattr(team, by))


def login(team, email, password=PASSWORD, portal="staff"):  # noqa: F811
    return team.http.post("/api/auth/login", json={"email": email, "password": password, "portal": portal})


# ---- Creating ----

@pytest.mark.parametrize(
    "by, role, expected",
    [
        ("root", "admin", 201),
        ("root", "support_agent", 201),
        ("admin", "support_agent", 201),
        ("admin", "admin", 201),
        ("sara", "support_agent", 403),
        ("ali", "admin", 403),
        ("admin", "customer", 422),
        ("admin", "owner", 422),
    ],
)
def test_who_may_create_which_account(team, by, role, expected):  # noqa: F811
    assert create(team, by, role).status_code == expected
    assert login(team, "nina@example.com").status_code == (200 if expected == 201 else 401)


@pytest.mark.parametrize("role, area", [("admin", "/api/admin/dashboard"), ("support_agent", "/api/agent/dashboard")])
def test_a_new_account_signs_in_with_the_staff_login_and_reaches_its_dashboard(team, role, area):  # noqa: F811
    assert "password" not in str(create(team, "root", role).json())
    signed_in = login(team, "nina@example.com").json()
    assert signed_in["role"] == role
    headers = {"Authorization": f"Bearer {signed_in['access_token']}"}
    assert team.http.get(area, headers=headers).status_code == 200
    assert login(team, "nina@example.com", portal="customer").status_code == 403


def test_the_password_is_stored_as_a_hash(team):  # noqa: F811
    create(team, "root")
    db = TestingSession()
    try:
        stored = db.query(User).filter_by(email="nina@example.com").one().password_hash
    finally:
        db.close()
    assert stored.startswith("pbkdf2_sha256$") and PASSWORD not in stored


def test_an_inactive_account_cannot_sign_in_until_it_is_activated(team):  # noqa: F811
    team.ids["nina"] = create(team, "admin", is_active=False).json()["id"]
    assert login(team, "nina@example.com").status_code == 401
    assert patch(team, "admin", "nina", is_active=True).status_code == 200
    assert login(team, "nina@example.com").status_code == 200


def test_new_accounts_need_a_free_email_and_a_long_enough_password(team):  # noqa: F811
    assert create(team, "root", email="SARA@example.com").status_code == 409
    assert create(team, "root", password="short").status_code == 422


# ---- Who may manage whom ----

def test_the_account_list_says_which_accounts_can_be_managed(team):  # noqa: F811
    def manageable(by):
        accounts = team.http.get("/api/admin/users", headers=getattr(team, by)).json()
        return {a["full_name"].lower() for a in accounts if a["can_manage"]}

    assert manageable("root") == {"admin", "sara", "omar", "ali", "zoe"}
    assert manageable("admin") == {"root", "sara", "omar", "ali", "zoe"}


@pytest.mark.parametrize("by, whom", [("sara", "admin"), ("ali", "admin"), ("ali", "zoe")])
def test_only_admins_manage_accounts(team, by, whom):  # noqa: F811
    assert patch(team, by, whom, full_name="Changed").status_code == 403
    assert patch(team, by, whom, password=NEW_PASSWORD).status_code == 403
    assert delete(team, by, whom).status_code == 403


def test_an_admin_manages_the_admin_they_created(team):  # noqa: F811
    team.ids["nina"] = create(team, "admin", "admin").json()["id"]
    assert patch(team, "admin", "nina", full_name="Nina Khan").json()["full_name"] == "Nina Khan"

    assert patch(team, "admin", "nina", is_active=False).status_code == 200
    assert login(team, "nina@example.com").status_code == 401
    assert patch(team, "admin", "nina", is_active=True).status_code == 200
    assert login(team, "nina@example.com").status_code == 200

    assert delete(team, "admin", "nina").status_code == 204
    assert login(team, "nina@example.com").status_code == 401


def test_a_removed_admin_loses_access_at_once(team):  # noqa: F811
    assert patch(team, "root", "admin", role="customer").json()["role"] == "customer"
    assert team.http.get("/api/admin/users", headers=team.admin).status_code == 403


# ---- Editing ----

def test_editing_details_changes_the_sign_in(team):  # noqa: F811
    edited = patch(team, "admin", "sara", full_name="Sara Khan", email="Sara.Khan@example.com", password=NEW_PASSWORD)
    assert (edited.json()["full_name"], edited.json()["email"]) == ("Sara Khan", "sara.khan@example.com")
    assert login(team, "sara@example.com").status_code == 401
    assert login(team, "sara.khan@example.com").status_code == 401  # the old password
    assert login(team, "sara.khan@example.com", NEW_PASSWORD).status_code == 200


def test_an_email_that_is_taken_is_refused(team):  # noqa: F811
    assert patch(team, "admin", "sara", email="omar@example.com").status_code == 409
    assert patch(team, "admin", "sara", email="sara@example.com").status_code == 200  # unchanged


def test_a_new_password_ends_older_sign_ins_but_other_edits_do_not(team):  # noqa: F811
    patch(team, "admin", "sara", full_name="Sara Khan")
    assert team.http.get("/api/auth/me", headers=team.sara).status_code == 200
    patch(team, "admin", "sara", password=NEW_PASSWORD)
    assert team.http.get("/api/auth/me", headers=team.sara).status_code == 401


@pytest.mark.parametrize("who", ["root", "admin"])
def test_admins_may_edit_their_own_details_but_not_remove_themselves(team, who):  # noqa: F811
    assert patch(team, who, who, full_name="New Name").status_code == 200
    assert patch(team, who, who, is_active=False).status_code == 409
    assert patch(team, who, who, role="support_agent").status_code == 409
    assert delete(team, who, who).status_code == 409


# ---- Deleting ----

def test_deleting_an_agent_keeps_their_tickets_and_messages(team):  # noqa: F811
    done, active = open_ticket(team.http, team.ali), open_ticket(team.http, team.ali)
    for ticket_id in (done, active):
        assign(team, ticket_id, "sara")
    team.http.post(f"/api/tickets/{done}/messages", json={"body": "Fixed"}, headers=team.sara)
    team.http.patch(f"/api/tickets/{done}", json={"status": "Closed"}, headers=team.sara)

    assert delete(team, "admin", "sara").status_code == 204

    assert team.http.get("/api/auth/me", headers=team.sara).status_code == 401
    assert login(team, "sara@example.com").status_code == 401
    tickets = team.http.get("/api/tickets", headers=team.admin).json()
    assert [(t["id"], t["status"], t["assigned_to_id"]) for t in tickets] == [(done, "Closed", None), (active, "Open", None)]
    [message] = team.http.get(f"/api/tickets/{done}/messages", headers=team.ali).json()
    assert message["author_name"] == "Sara"
    assert delete(team, "admin", "sara").status_code == 404


def test_a_deleted_customers_tickets_do_not_go_to_the_next_account(team):  # noqa: F811
    open_ticket(team.http, team.zoe)
    assert delete(team, "admin", "zoe").status_code == 204
    # SQLite gives the freed ID to the next account.
    body = {"full_name": "Next", "email": "next@example.com", "password": PASSWORD}
    assert team.http.post("/api/auth/register", json=body).status_code == 201
    token = login(team, "next@example.com", portal="customer").json()["access_token"]
    assert team.http.get("/api/tickets", headers={"Authorization": f"Bearer {token}"}).json() == []
    assert len(ticket_ids(team, "admin")) == 1


# ---- The command that makes the first admin ----

@pytest.fixture
def command(team, monkeypatch):  # noqa: F811
    """Runs scripts/create_staff.py on the test database, with these answers to its questions."""
    monkeypatch.setattr(create_staff, "SessionLocal", TestingSession)
    monkeypatch.setattr(create_staff, "engine", test_engine)

    def run(*options, answers=(), password=PASSWORD):
        replies = iter(answers)
        monkeypatch.setattr("sys.argv", ["create_staff.py", *options])
        monkeypatch.setattr(builtins, "input", lambda question: next(replies))
        monkeypatch.setattr(create_staff.getpass, "getpass", lambda question: password)
        return create_staff.main()

    return run


def test_the_command_creates_an_admin(team, command):  # noqa: F811
    assert command(answers=["Boss@example.com", "The Boss"]) == 0
    assert login(team, "boss@example.com").json()["role"] == "admin"


def test_the_command_can_upgrade_an_existing_account_after_asking(team, command):  # noqa: F811
    assert command("--email", "ali@example.com", answers=["no"]) == 1
    assert login(team, "ali@example.com", portal="customer").json()["role"] == Role.CUSTOMER.value
    assert command("--email", "ali@example.com", answers=["yes"]) == 0
    assert login(team, "ali@example.com").json()["role"] == "admin"


def test_the_command_refuses_bad_input(command):
    assert command(answers=["not-an-email"]) == 1
    assert command(answers=["x@example.com", " "]) == 1
    assert command(answers=["x@example.com", "X"], password="short") == 1


# ---- The first admin, from the sign-in page ----

FIRST = {"full_name": "First Admin", "email": "first@example.com", "password": PASSWORD}


def visitor(address="127.0.0.1", host="127.0.0.1:8000", **headers):
    return TestClient(app, base_url=f"http://{host}", client=(address, 5000), headers=headers)


def test_the_first_admin_is_made_on_the_sign_in_page_only_once(open_client):
    here = visitor()
    assert here.get("/api/auth/first-admin").json() == {"needed": True}
    assert here.post("/api/auth/first-admin", json=FIRST).json()["role"] == "admin"
    signed_in = here.post("/api/auth/login", json={"email": FIRST["email"], "password": PASSWORD, "portal": "staff"})
    headers = {"Authorization": f"Bearer {signed_in.json()['access_token']}"}
    assert here.get("/api/admin/dashboard", headers=headers).status_code == 200

    assert here.get("/api/auth/first-admin").json() == {"needed": False}
    assert here.post("/api/auth/first-admin", json={**FIRST, "email": "two@example.com"}).status_code == 403


@pytest.mark.parametrize(
    "who",
    [
        {"address": "192.168.1.20"},
        {"host": "support.example.com"},
        {"x-forwarded-for": "203.0.113.9"},
    ],
)
def test_other_computers_cannot_make_the_first_admin(open_client, who):
    outsider = visitor(**who)
    assert outsider.get("/api/auth/first-admin").json() == {"needed": False}
    assert outsider.post("/api/auth/first-admin", json=FIRST).status_code == 403


def test_the_first_admin_needs_a_free_email(open_client):
    here = visitor()
    here.post("/api/auth/register", json=FIRST)
    assert here.post("/api/auth/first-admin", json=FIRST).status_code == 409
    assert here.get("/api/auth/first-admin").json() == {"needed": True}


def test_a_deactivated_admin_does_not_reopen_the_form(team):  # noqa: F811
    patch(team, "root", "admin", is_active=False)
    delete(team, "root", "admin")
    assert visitor().get("/api/auth/first-admin").json() == {"needed": False}
