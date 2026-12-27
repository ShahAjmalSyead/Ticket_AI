"""The MCP tool server: what it offers, the approval checks on write tools, the shared token, and a real HTTP call."""

import asyncio
import socket
import threading
import time

import httpx
import pytest
import uvicorn

from app.repositories.note_repository import NoteRepository
from app.workflows.mcp_client import TRANSIENT_CODES, MCPToolClient, ToolCallError
from support_mcp.backend import BackendClient, BackendError
from support_mcp.catalog import BY_NAME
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


def test_invalid_arguments_are_refused_before_any_call_is_made(client):
    mcp = build_mcp(SupportTools(AppBackend(client)))

    with pytest.raises(Exception):
        asyncio.run(mcp.call_tool("get_ticket", {"ticket_id": "not-a-number"}))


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
    app = build_app(SupportTools(AppBackend(client)), TOKEN, "127.0.0.1", port)
    server, thread = start_server(app, port)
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
    finally:
        server.should_exit = True
        thread.join(timeout=10)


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
