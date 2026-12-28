"""The MCP tool server: what it offers, the approval checks on write tools, the shared token, and a real HTTP call."""

import asyncio
import re
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from mcp.server.fastmcp.exceptions import ToolError

from app.api.workflows import get_tool_client
from app.core.config import settings
from app.main import app
from app.repositories.note_repository import NoteRepository
from app.workflows.mcp_client import TRANSIENT_CODES, MCPToolClient, ToolCallError
from support_mcp.backend import BackendClient, BackendError
from support_mcp.catalog import BY_NAME
from support_mcp.__main__ import main as start_mcp_server
from support_mcp.config import mcp_settings
from support_mcp.server import BearerTokenAuth, build_app, build_mcp
from support_mcp.tools import SupportTools, ToolFailure
from tests.mcp_helpers import AppBackend

TOKEN = "test-token-that-is-long-enough-1234"
RUN_ID = "b" * 32


class ScriptedBackend:
    """Answers the approval lookup with a fixed run, and records every write it is asked to make."""

    def __init__(self, run=None):
        self.run = run
        self.sent: list[tuple[str, str, dict | None]] = []

    def request(self, method, path, json=None, params=None):
        if method == "GET" and path.startswith("/api/workflows/"):
            if self.run is None:
                raise BackendError(404, "There is no workflow run with that ID")
            return self.run
        self.sent.append((method, path, json))
        return {"ok": True}


def approved_run(ticket_id=7, decision="approve", value="Under Review"):
    return {
        "run_id": RUN_ID,
        "ticket_id": ticket_id,
        "decision": {"decision": decision, "reviewer_id": 1},
        "proposed_actions": [
            {"action": "add_internal_note", "ticket_id": ticket_id, "value": "AI suggestion: check the card", "reason": "r"},
            {"action": "set_status", "ticket_id": ticket_id, "value": value, "reason": "r"},
        ],
    }


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(app, port):
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    assert server.started, "the MCP test server did not start"
    return server, thread


# ---- What the server offers ----

def test_the_server_offers_exactly_the_catalog_tools_with_their_annotations(client):
    mcp = build_mcp(SupportTools(AppBackend(client)))

    listed = asyncio.run(mcp.list_tools())

    assert {tool.name for tool in listed} == set(BY_NAME)
    for tool in listed:
        assert tool.annotations.readOnlyHint == BY_NAME[tool.name].read_only
        assert tool.annotations.destructiveHint == (not BY_NAME[tool.name].read_only)


def test_every_tool_argument_is_documented(client):
    guide = (Path(__file__).parent.parent / "docs" / "16-agent-workflow.md").read_text(encoding="utf-8")
    documented = set(re.findall(r"^\| `(\w+)` \| `(\w+)` \|", guide, re.MULTILINE))

    listed = asyncio.run(build_mcp(SupportTools(AppBackend(client))).list_tools())

    assert documented == {(tool.name, argument) for tool in listed for argument in tool.inputSchema["properties"]}


def test_the_readme_lists_the_tools_and_the_settings_are_documented():
    root = Path(__file__).parent.parent
    listed = re.findall(r"^\| `(\w+)` \| (Read|Write) \| (No|\*\*Yes\*\*) \|", (root / "README.md").read_text(encoding="utf-8"), re.M)
    assert listed == [
        (t.name, "Read" if t.read_only else "Write", "**Yes**" if t.requires_approval else "No") for t in BY_NAME.values()
    ]
    settings_page = (root / "docs" / "09-configuration.md").read_text(encoding="utf-8")
    for name in re.findall(r"^([A-Z_]+)=", (root / ".env.example").read_text(encoding="utf-8"), re.M):
        assert f"`{name}`" in settings_page, name


def test_no_tool_gives_raw_database_or_shell_access():
    forbidden = ("sql", "query", "shell", "exec", "file", "credential", "secret")
    for name in BY_NAME:
        assert not any(word in name for word in forbidden), name


# ---- Read tools ----

def test_list_tickets_passes_the_escalation_filter_and_limits_the_result():
    class Backend:
        def request(self, method, path, json=None, params=None):
            self.params = params
            return [{"id": i} for i in range(5)]

    backend = Backend()
    result = SupportTools(backend).list_tickets(escalated=True, limit=2)

    assert backend.params == {"escalated": "true"}
    assert result == [{"id": 0}, {"id": 1}]


def test_a_backend_refusal_becomes_a_tool_failure_with_its_status():
    class Backend:
        def request(self, method, path, json=None, params=None):
            raise BackendError(403, "Only support staff can do this")

    with pytest.raises(ToolFailure) as exc:
        SupportTools(Backend()).get_ticket(1)

    assert exc.value.code == "backend_403"


@pytest.mark.parametrize(
    "tool, arguments",
    [
        ("get_ticket", {"ticket_id": "not-a-number"}),
        ("get_ticket", {"ticket_id": 0}),
        ("get_ticket", {}),
        ("list_tickets", {"limit": 101}),
        ("search_knowledge_base", {"query": ""}),
        ("search_knowledge_base", {"query": "refund", "top_k": 11}),
        ("update_ticket_status", {"ticket_id": 7, "status": "Deleted", "run_id": RUN_ID}),
        ("update_ticket_status", {"ticket_id": 7, "status": "Closed", "run_id": "short"}),
        ("add_internal_note", {"ticket_id": 7, "text": "", "run_id": RUN_ID, "idempotency_key": "k"}),
        ("add_internal_note", {"ticket_id": 7, "text": "x" * 2001, "run_id": RUN_ID, "idempotency_key": "k"}),
        ("add_internal_note", {"ticket_id": 7, "text": "x", "run_id": RUN_ID}),
    ],
)
def test_invalid_arguments_are_refused_before_any_call_is_made(tool, arguments):
    class Untouched:
        def request(self, *args, **kwargs):
            pytest.fail("the support system was called")

    with pytest.raises(ToolError, match="validation error"):
        asyncio.run(build_mcp(SupportTools(Untouched())).call_tool(tool, arguments))


# ---- Write tools: only an approved change in a run gets through ----

def test_an_approved_note_and_status_change_are_sent_to_the_backend():
    backend = ScriptedBackend(approved_run())
    tools = SupportTools(backend)

    tools.add_internal_note(7, "AI suggestion: check the card", run_id=RUN_ID, idempotency_key=f"{RUN_ID}:0")
    tools.update_ticket_status(7, "Under Review", run_id=RUN_ID)

    assert backend.sent[0] == (
        "POST",
        "/api/tickets/7/notes",
        {"text": "AI suggestion: check the card", "idempotency_key": f"{RUN_ID}:0", "run_id": RUN_ID},
    )
    assert backend.sent[1] == ("PATCH", "/api/tickets/7", {"status": "Under Review"})


@pytest.mark.parametrize(
    "run, code",
    [
        (None, "unknown_run"),
        (approved_run(decision="reject"), "not_approved"),
        (dict(approved_run(), decision=None), "not_approved"),
        (approved_run(ticket_id=8), "wrong_ticket"),
    ],
)
def test_a_write_is_refused_unless_the_run_approved_it_for_this_ticket(run, code):
    backend = ScriptedBackend(run)

    with pytest.raises(ToolFailure) as exc:
        SupportTools(backend).update_ticket_status(7, "Under Review", run_id=RUN_ID)

    assert exc.value.code == code
    assert backend.sent == []


def test_a_change_that_was_not_in_the_approved_plan_is_refused():
    backend = ScriptedBackend(approved_run(value="Under Review"))

    with pytest.raises(ToolFailure) as exc:
        SupportTools(backend).update_ticket_status(7, "Closed", run_id=RUN_ID)

    assert exc.value.code == "not_in_plan"
    assert backend.sent == []


# ---- The shared token ----

def test_the_server_will_not_start_without_a_token():
    with pytest.raises(ValueError):
        build_app(SupportTools(ScriptedBackend()), token="")


def test_requests_without_the_right_token_are_refused():
    async def inner_app(scope, receive, send):
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b"ok"})

    async def run():
        transport = httpx.ASGITransport(app=BearerTokenAuth(inner_app, TOKEN))
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as http:
            missing = await http.get("/mcp")
            wrong = await http.get("/mcp", headers={"Authorization": "Bearer nope"})
            right = await http.get("/mcp", headers={"Authorization": f"Bearer {TOKEN}"})
        return missing.status_code, wrong.status_code, right.status_code

    assert asyncio.run(run()) == (401, 401, 200)


# ---- A real call over HTTP, through the MCP SDK ----

def test_the_workflow_client_reads_a_ticket_over_http(client):
    ticket_id = client.post(
        "/api/tickets",
        json={"customer_name": "Ali Khan", "customer_email": "ali@example.com", "subject": "Hi", "description": "Help"},
    ).json()["id"]
    port = free_port()
    tool_app = build_app(SupportTools(AppBackend(client)), TOKEN, "127.0.0.1", port)
    server, thread = start_server(tool_app, port)
    try:
        url = f"http://127.0.0.1:{port}/mcp"

        ticket = MCPToolClient(url, TOKEN, timeout_seconds=10).call("get_ticket", {"ticket_id": ticket_id})
        assert ticket["id"] == ticket_id

        with pytest.raises(ToolCallError) as refused:
            MCPToolClient(url, TOKEN, timeout_seconds=10).call(
                "update_ticket_status", {"ticket_id": ticket_id, "status": "Closed", "run_id": RUN_ID}
            )
        assert refused.value.code == "unknown_run"
        assert refused.value.transient is False

        with pytest.raises(ToolCallError):
            MCPToolClient(url, "wrong-token-value-that-is-long-enough", timeout_seconds=10).call(
                "get_ticket", {"ticket_id": ticket_id}
            )

        health = MCPToolClient(url, TOKEN, timeout_seconds=10).health()
        assert (health["status"], health["connected"], health["support_system"]) == ("ok", True, True)
        assert health["missing_tools"] == [] and health["error"] is None
        refused = MCPToolClient(url, "wrong-token", timeout_seconds=10).health()
        assert (refused["status"], refused["connected"]) == ("problem", False)
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_health_tells_when_the_tool_server_cannot_reach_the_support_system():
    class Backend:
        def request(self, method, path, json=None, params=None):
            raise BackendError(401, "secret detail")

    port = free_port()
    server, thread = start_server(build_app(SupportTools(Backend()), TOKEN, "127.0.0.1", port), port)
    try:
        health = MCPToolClient(f"http://127.0.0.1:{port}/mcp", TOKEN, timeout_seconds=10).health()
    finally:
        server.should_exit = True
        thread.join(timeout=10)
    assert (health["connected"], health["support_system"], health["error"]) == (True, False, "backend_401")
    assert health["status"] == "problem" and "secret" not in str(health)


@pytest.mark.parametrize("token, error", [("", "not_configured"), (TOKEN, "unavailable")])
def test_health_reports_a_server_that_is_not_there(client, token, error):
    app.dependency_overrides[get_tool_client] = lambda: MCPToolClient("http://127.0.0.1:1/mcp", token, timeout_seconds=3)

    response = client.get("/api/mcp/health")

    assert response.status_code == 200
    assert (response.json()["status"], response.json()["connected"], response.json()["error"]) == ("problem", False, error)


def test_staff_can_list_the_tools_and_what_they_need(client):
    tools = {tool["name"]: tool for tool in client.get("/api/mcp/tools").json()}

    assert set(tools) == set(BY_NAME)
    assert {name for name, tool in tools.items() if tool["requires_approval"]} == {"update_ticket_status", "add_internal_note"}
    assert all(tool["read_only"] != tool["requires_approval"] and tool["role"] for tool in tools.values())


def test_the_client_refuses_a_tool_that_is_not_in_the_catalog():
    with pytest.raises(ToolCallError) as exc:
        MCPToolClient("http://127.0.0.1:1/mcp", TOKEN, timeout_seconds=1).call("run_sql", {"query": "drop"})

    assert exc.value.code == "unknown_tool"


@pytest.mark.parametrize(
    "error, code", [(httpx.ConnectError("refused at http://secret-host"), 503), (httpx.ReadTimeout("slow"), 504)]
)
def test_a_support_system_that_is_down_is_a_passing_problem(error, code):
    def fail(request):
        raise error

    backend = BackendClient("http://app", "a@example.com", "x", 1, transport=httpx.MockTransport(fail))
    with pytest.raises(ToolFailure) as failure:
        SupportTools(backend).get_ticket(1)
    assert failure.value.code == f"backend_{code}" and failure.value.code in TRANSIENT_CODES
    assert "secret-host" not in str(failure.value)


def test_two_notes_with_one_key_at_the_same_moment_add_one_note(client, sample_ticket, monkeypatch):
    ticket_id = client.post("/api/tickets", json=sample_ticket).json()["id"]
    body = {"text": "Checked", "idempotency_key": "run:0"}
    first = client.post(f"/api/tickets/{ticket_id}/notes", json=body).json()

    # The second request looks before the first one has saved, so it finds nothing and tries to add the note.
    real, looks = NoteRepository.by_key, []
    monkeypatch.setattr(NoteRepository, "by_key", lambda self, key: real(self, key) if looks else looks.append(key))
    second = client.post(f"/api/tickets/{ticket_id}/notes", json=body)

    assert second.status_code == 201 and second.json()["id"] == first["id"]
    assert len(client.get(f"/api/tickets/{ticket_id}/notes").json()) == 1


# ---- Starting the server, and what the client does with each kind of answer ----

def test_the_start_command_stops_with_a_message_when_the_token_is_missing(monkeypatch, capsys):
    monkeypatch.setattr(mcp_settings, "server_token", "")
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: pytest.fail("the server was started"))

    assert start_mcp_server() == 1
    assert "MCP_SERVER_TOKEN is not set" in capsys.readouterr().err


def test_the_start_command_serves_on_the_configured_address_without_showing_secrets(monkeypatch, capsys):
    monkeypatch.setattr(mcp_settings, "server_token", TOKEN)
    monkeypatch.setattr(mcp_settings, "service_password", "service-password")
    started = {}
    monkeypatch.setattr(uvicorn, "run", lambda app, **options: started.update(options, app=app))

    assert start_mcp_server() == 0
    assert (started["host"], started["port"]) == (mcp_settings.host, mcp_settings.port)
    assert isinstance(started["app"], BearerTokenAuth)
    shown = "".join(capsys.readouterr())
    assert TOKEN not in shown and "service-password" not in shown


class AnswerBackend:
    """A support system that gives one prepared answer to every request."""

    def __init__(self):
        self.answer, self.wait_for = None, None

    def request(self, method, path, json=None, params=None):
        if self.wait_for:
            self.wait_for.wait(timeout=10)
        return self.answer


@pytest.fixture(scope="module")
def tool_server():
    """One real MCP server on a free port. Tests set backend.answer to choose what the tools return."""
    backend, port = AnswerBackend(), free_port()
    server, thread = start_server(build_app(SupportTools(backend), TOKEN, "127.0.0.1", port), port)
    yield backend, f"http://127.0.0.1:{port}/mcp"
    server.should_exit = True
    thread.join(timeout=10)


@pytest.mark.parametrize(
    "tool, arguments, answer",
    [
        ("get_ticket", {"ticket_id": 7}, {"id": 7, "subject": "Zahlung für Bücher"}),
        ("search_knowledge_base", {"query": "refund"}, {"results": [{"chunk_id": 3}, {"chunk_id": 4}]}),
        ("get_ticket_history", {"ticket_id": 7}, {"runs": [], "notes": [{"text": "Checked"}]}),
        ("list_tickets", {}, [{"id": 1}, {"id": 2}, {"id": 3}]),
        ("list_tickets", {}, [{"id": 1}]),
        ("list_tickets", {}, []),
    ],
)
def test_the_answer_arrives_complete_and_in_its_own_form(tool_server, tool, arguments, answer):
    backend, url = tool_server
    backend.answer = answer
    assert MCPToolClient(url, TOKEN, timeout_seconds=10).call(tool, arguments) == answer


@pytest.mark.parametrize("answer", ["plain words, not data", 5, None])
def test_an_unreadable_answer_is_an_error_and_is_not_tried_again(tool_server, answer):
    backend, url = tool_server
    backend.answer = answer
    with pytest.raises(ToolCallError) as exc:
        MCPToolClient(url, TOKEN, timeout_seconds=10).call("get_ticket", {"ticket_id": 7})
    assert (exc.value.code, exc.value.transient) == ("bad_response", False)


def test_arguments_refused_by_the_server_are_not_tried_again(tool_server):
    with pytest.raises(ToolCallError) as exc:
        MCPToolClient(tool_server[1], TOKEN, timeout_seconds=10).call("get_ticket", {"ticket_id": 0})
    assert (exc.value.code, exc.value.transient) == ("tool_error", False)


def test_a_slow_tool_is_given_up_after_the_timeout(tool_server):
    backend, url = tool_server
    backend.answer, backend.wait_for = {"id": 7}, threading.Event()
    try:
        with pytest.raises(ToolCallError) as exc:
            MCPToolClient(url, TOKEN, timeout_seconds=1).call("get_ticket", {"ticket_id": 7})
    finally:
        backend.wait_for.set()
        backend.wait_for = None
    assert (exc.value.code, exc.value.transient) == ("timeout", True)


def test_a_server_that_is_not_there_is_a_passing_problem_without_secrets_in_the_text():
    url = f"http://127.0.0.1:{free_port()}/mcp"
    with pytest.raises(ToolCallError) as exc:
        MCPToolClient(url, TOKEN, timeout_seconds=5).call("get_ticket", {"ticket_id": 7})
    assert (exc.value.code, exc.value.transient) == ("unavailable", True)
    assert TOKEN not in str(exc.value) and url not in str(exc.value)


def test_another_program_on_the_address_is_an_error():
    async def web_page(scope, receive, send):
        if scope["type"] != "http":
            return
        await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/html")]})
        await send({"type": "http.response.body", "body": b"<h1>Hello</h1>"})

    port = free_port()
    server, thread = start_server(web_page, port)
    try:
        client = MCPToolClient(f"http://127.0.0.1:{port}/mcp", TOKEN, timeout_seconds=2)
        with pytest.raises(ToolCallError):
            client.call("get_ticket", {"ticket_id": 7})
        assert client.health()["connected"] is False
    finally:
        server.should_exit = True
        thread.join(timeout=10)


def test_health_names_a_tool_that_the_server_does_not_offer(tool_server, monkeypatch):
    backend, url = tool_server
    backend.answer = []
    monkeypatch.setitem(BY_NAME, "new_tool", BY_NAME["get_ticket"])
    health = MCPToolClient(url, TOKEN, timeout_seconds=10).health()
    assert (health["status"], health["connected"], health["missing_tools"]) == ("problem", True, ["new_tool"])


# ---- The tests themselves stay on this computer ----

def test_tests_cannot_reach_the_internet_or_the_real_tool_server():
    assert settings.mcp_server_token == "" and settings.database_url == "sqlite://"
    with pytest.raises(httpx.ConnectError, match="may not use the internet"):
        httpx.get("https://api.openai.com/v1/models")

    async def ask():
        async with httpx.AsyncClient() as http:
            await http.get("https://api.openai.com/v1/models")

    with pytest.raises(httpx.ConnectError):
        asyncio.run(ask())
    with socket.socket() as s, pytest.raises(OSError, match="may not use the internet"):
        s.connect(("192.0.2.1", 443))
