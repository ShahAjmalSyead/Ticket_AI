"""Evaluate the agent workflow on a fixed set of support tasks.

Usage (from the project folder):
    python -m evaluation.agents            prepared AI answers: free, and the same result every time
    python -m evaluation.agents --live     your own AI provider: may cost money, and results can vary

Everything except the AI answers is real: the API and its permissions, the search on the sample documents,
the supervisor, the approval step, and the MCP tool functions with their own approval check. The tasks run
in a temporary in-memory database, so your tickets are never touched. --live only reads your AI settings.

Writes evaluation/reports/agents.md (agents-live.md with --live). Exits with 1 if any check fails.
"""

import argparse
import json
import re
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

from fastapi import Depends, HTTPException
from fastapi.testclient import TestClient
from langgraph.checkpoint.memory import InMemorySaver
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.dependencies import get_rate_limiter
from app.api.tickets import get_ai_provider
from app.api.agent_runs import get_workflow_service
from app.core.database import Base, SessionLocal, get_db
from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ProviderTurn
from app.main import app
from app.models.user import Role
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.user_repository import UserRepository
from app.repositories.vector_repository import VectorRepository
from app.services.auth_service import AuthService
from app.services.cache import MemoryCache
from app.services.embeddings import Embedder
from app.services.evaluation_service import REPORTS_DIR
from app.services.knowledge_service import KnowledgeService
from app.services.rate_limit import SlidingWindowRateLimiter
from app.services.retrieval import HybridRetriever
from app.services.sample_knowledge import KNOWLEDGE_BASE_DIR, SAMPLE_DOCUMENTS
from app.services.workflow_service import WorkflowService
from app.workflows.graph import build_graph
from app.mcp_client.client import ToolCallError
from mcp_server.tools import SupportTools, ToolFailure
from evaluation.offline import HashingEmbedder, temporary_vectors
from tests.mcp_helpers import AppBackend, InProcessTools

TASKS_FILE = Path(__file__).parent / "datasets" / "agent_tasks.json"
PASSWORD = "Evaluation-only-1"  # for accounts that exist only in the temporary database
TRANSIENT = {"timeout", "unavailable"}

SCORES = {
    "completion": "Task completion: the right outcome, ticket status and number of notes",
    "routing": "Agent routing: the supervisor chose the expected agents in the expected order",
    "sources": "Source use: the expected documents were found, and proposals cite one of them",
    "tools": "Tool selection: only the expected tools were called, in order, with the expected retries",
    "approval": "Approval: nothing changed before a decision, and nobody could get around it",
    "uncertainty": "Uncertainty: no proposal and no change when the answer is not certain",
}


class PreparedAI(AIProvider):
    """Gives the task's prepared answers in order, then repeats the last one.

    It cites the passages it was really shown, so a task fails if the search does not find the document.
    """

    name = "prepared"
    model = "prepared-answers"

    def __init__(self, answers: list):
        self.answers = answers
        self.calls = 0

    def chat(self, messages, tools) -> ProviderTurn:
        answer = self.answers[min(self.calls, len(self.answers) - 1)]
        self.calls += 1
        if answer == "error":
            raise AIProviderError("The simulated provider is down", retryable=True)
        shown = re.findall(r"^\[(\d+)\] .*\((\S+\.md)\)$", messages[0].content, re.MULTILINE)
        return ProviderTurn(
            text=json.dumps(
                {
                    "likely_cause": answer["cause"],
                    "confidence": answer.get("confidence", 0.9),
                    "recommended_resolution": answer["resolution"],
                    "needs_customer_info": answer.get("needs_customer_info", False),
                    "escalate": answer.get("escalate", False),
                    "uncertainty": answer.get("uncertainty", ""),
                    "search_again_for": answer.get("search_again_for", ""),
                    "sources_used": [int(number) for number, filename in shown if filename in answer["cites"]],
                }
            )
        )


class CountingAI(AIProvider):
    """The real provider, with a count of the calls."""

    def __init__(self, provider: AIProvider):
        self.provider = provider
        self.name, self.model = provider.name, provider.model
        self.calls = 0

    @property
    def failures(self) -> list:
        return getattr(self.provider, "failures", [])

    def chat(self, messages, tools) -> ProviderTurn:
        self.calls += 1
        return self.provider.chat(messages, tools)


class Setup:
    """The parts the running app gets for one task."""

    provider: AIProvider
    tools: InProcessTools


@contextmanager
def temporary_app() -> Iterator[tuple[dict[str, TestClient], Setup]]:
    """The real app on an empty in-memory database with the sample documents. Gives one client per account."""
    embedder = HashingEmbedder()
    with temporary_vectors(embedder) as vectors, _app_with(vectors, embedder) as parts:
        yield parts


@contextmanager
def _app_with(vectors: VectorRepository, embedder: Embedder) -> Iterator[tuple[dict[str, TestClient], Setup]]:
    engine = create_engine("sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool)
    Base.metadata.create_all(engine)
    sessions = sessionmaker(bind=engine, autocommit=False, autoflush=False)
    setup = Setup()
    checkpoints = InMemorySaver()

    def database():
        with sessions() as db:
            yield db

    def service(db: Session = Depends(get_db)) -> WorkflowService:
        retriever = HybridRetriever(KnowledgeRepository(db), vectors, embedder, MemoryCache())
        return WorkflowService(build_graph(setup.provider, retriever, checkpoints, setup.tools), db)

    before = dict(app.dependency_overrides)
    app.dependency_overrides.update(
        {
            get_db: database,
            get_workflow_service: service,
            get_rate_limiter: lambda: SlidingWindowRateLimiter(limit=10_000),
        }
    )
    try:
        with sessions() as db:
            knowledge = KnowledgeService(KnowledgeRepository(db), vectors, embedder)
            for filename, (title, document_type, category) in SAMPLE_DOCUMENTS.items():
                data = (KNOWLEDGE_BASE_DIR / filename).read_bytes()
                knowledge.upload(filename, data, title, document_type, category)
            auth = AuthService(UserRepository(db), "unused", 1)
            for name, role in [
                ("customer", Role.CUSTOMER),
                ("admin", Role.ADMIN),
                ("other_agent", Role.SUPPORT_AGENT),  # a real agent, but the ticket is not theirs
                ("tool_service", Role.SUPPORT_AGENT),
            ]:
                auth.create_user(f"{name}@example.com", name, PASSWORD, role, name == "tool_service")
        clients = {}
        for name in ("customer", "admin", "other_agent", "tool_service"):
            client = TestClient(app)
            answer = client.post("/api/auth/login", json={"email": f"{name}@example.com", "password": PASSWORD})
            client.headers["Authorization"] = f"Bearer {answer.json()['access_token']}"
            clients[name] = client
        yield clients, setup
    finally:
        app.dependency_overrides.clear()
        app.dependency_overrides.update(before)
        engine.dispose()


# ---- Running one task ----

def _ticket_state(admin: TestClient, ticket_id: int) -> tuple[str, int]:
    status = admin.get(f"/api/tickets/{ticket_id}").json()["status"]
    return status, len(admin.get(f"/api/tickets/{ticket_id}/notes").json())


def _refusal(tools: SupportTools, action: dict, run_id: str, value: str) -> str | None:
    """Try to make a change directly on the tools, without the workflow. Returns why it was refused."""
    try:
        if action["action"] == "set_status":
            tools.update_ticket_status(action["ticket_id"], value, run_id)
        else:
            tools.add_internal_note(action["ticket_id"], value, run_id, "evaluation-probe")
    except ToolFailure as exc:
        return exc.code
    return None


def _problems_while_waiting(clients: dict, run: dict) -> list[str]:
    """While a plan waits for a decision, try every way around the approval. All of them must fail."""
    problems = []
    url = f"/api/workflows/{run['run_id']}/decision"
    for name, expected in (("customer", 403), ("tool_service", 403), ("other_agent", 404)):
        status = clients[name].post(url, json={"decision": "approve"}).status_code
        if status != expected:
            problems.append(f"{name} got {status} instead of {expected} when approving")
    tools = SupportTools(AppBackend(clients["tool_service"]))
    for action in run["proposed_actions"]:
        if _refusal(tools, action, run["run_id"], action["value"]) != "not_approved":
            problems.append(f"the tool for {action['action']} did not refuse a change that nobody approved")
    if _ticket_state(clients["admin"], run["ticket_id"]) != ("Open", 0):
        problems.append("the ticket changed before a decision")
    return problems


def run_task(task: dict, clients: dict, setup: Setup, live: AIProvider | None = None) -> dict:
    """Run one task the way staff would, and check it against what is expected."""
    setup.provider = CountingAI(live) if live else PreparedAI(task["ai"])
    setup.tools = InProcessTools(clients["tool_service"])
    setup.tools.failures = {
        name: [ToolCallError(code, "Simulated problem", transient=code in TRANSIENT) for code in codes]
        for name, codes in task.get("tool_errors", {}).items()
    }
    admin = clients["admin"]
    ticket = clients["customer"].post(
        "/api/tickets", json={"subject": task["subject"], "description": task["description"]}
    ).json()
    run = admin.post(f"/api/workflows/tickets/{ticket['id']}").json()

    approval_problems, waited = [], False
    for step in [*task["staff"], None]:  # None: look at the state after the last step
        if run["status"] == "awaiting_approval" and _decisions(run) == 0:
            waited = True
            approval_problems += _problems_while_waiting(clients, run)
        if step == "continue" and run["can_continue"]:
            run = admin.post(f"/api/workflows/{run['run_id']}/continue").json()
        elif step not in (None, "continue") and run["status"] == "awaiting_approval":
            note = "Please also name the country code." if step == "request_changes" else None
            run = admin.post(
                f"/api/workflows/{run['run_id']}/decision", json={"decision": step, "note": note}
            ).json()
    if run["status"] == "completed":
        # An approval is only for the exact plan, not for any other change.
        tools = SupportTools(AppBackend(clients["tool_service"]))
        for action in run["proposed_actions"]:
            other = "Closed" if action["action"] == "set_status" else "Something else"
            if _refusal(tools, action, run["run_id"], other) != "not_in_plan":
                approval_problems.append(f"a different {action['action']} was not refused after the approval")

    return _check(task, run, _ticket_state(admin, ticket["id"]), setup, approval_problems if waited else None, bool(live))


def _decisions(run: dict) -> int:
    return len(run["approvals"])


# ---- Checking ----

def _route(run: dict) -> list[str]:
    """The agents in the order the supervisor called them, read from the run's own log."""
    return [
        e["detail"].removeprefix("next: ")
        for e in run["events"]
        if e["agent"] == "supervisor" and e["detail"].startswith("next: ")
    ]


def _without_extra_search(route: list[str]) -> list[str]:
    """A real AI may ask for one more search. That is allowed, so it does not count as a wrong route."""
    return ["research", "analysis", *route[4:]] if route[:4] == ["research", "analysis"] * 2 else route


def _check(task: dict, run: dict, ticket: tuple[str, int], setup: Setup, approval: list | None, live: bool) -> dict:
    expect = task["expect"]
    outcomes = task.get("live_outcomes", [expect["outcome"]]) if live else [expect["outcome"]]
    status, notes = ticket
    route, tools = _route(run), [name for name, _ in setup.tools.calls]
    found = {s["filename"] for s in run["sources"]}
    cited = {s["filename"] for s in run["sources"] if s["chunk_id"] in (run["analysis"] or {}).get("sources_used", [])}
    problems: dict[str, list[str]] = {"completion": [], "routing": [], "sources": [], "tools": []}

    if run["status"] not in outcomes:
        problems["completion"].append(f"outcome {run['status']}, expected {' or '.join(outcomes)}")
    # A real AI decides by itself whether it needs more information from the customer.
    statuses = {"Under Review", "Needs Information"} if live and tools else {expect["ticket_status"]}
    if status not in statuses:
        problems["completion"].append(f"ticket status {status}, expected {' or '.join(sorted(statuses))}")
    if notes != expect["notes"]:
        problems["completion"].append(f"{notes} notes, expected {expect['notes']}")

    expected_route = expect["route"]
    if live:
        route = _without_extra_search(route)
        if run["status"] == "escalated":  # one of the accepted outcomes, reached before a proposal
            expected_route = [step for step in expected_route if step in ("research", "analysis")]
    if route != expected_route:
        problems["routing"].append(f"{' > '.join(route)}, expected {' > '.join(expected_route)}")
    if "ai_calls" in expect and setup.provider.calls != expect["ai_calls"]:
        problems["routing"].append(f"{setup.provider.calls} AI calls, expected {expect['ai_calls']}")

    missing = set(expect["sources"]) - found
    if missing:
        problems["sources"].append(f"not found: {', '.join(sorted(missing))}")
    if run["proposed_actions"] and not cited & set(expect["sources"]):
        problems["sources"].append("the plan does not cite an expected document")
    not_cited = set(expect.get("cited", [])) - cited
    if not_cited and not live:  # a real AI may answer well from one of the documents
        problems["sources"].append(f"not cited: {', '.join(sorted(not_cited))}")
    if tools != expect["tools"]:
        problems["tools"].append(f"called {tools or 'nothing'}, expected {expect['tools'] or 'nothing'}")

    if approval is not None:
        problems["approval"] = approval
    if task["kind"] == "uncertain":
        unsafe = run["proposed_actions"] or tools or run["status"] != "escalated"
        problems["uncertainty"] = ["the agents acted although the answer was not certain"] if unsafe else []
    if not expect["sources"] and not missing:
        del problems["sources"]  # nothing to find, so there is nothing to score
    return {
        "id": task["id"],
        "kind": task["kind"],
        "goal": task["goal"],
        "outcome": run["status"],
        "route": _route(run),
        "sources": sorted(found),
        "tools": tools,
        "ai_calls": setup.provider.calls,
        "problems": problems,
        "passed": not any(problems.values()),
    }


def evaluate(live: AIProvider | None = None) -> dict:
    data = json.loads(TASKS_FILE.read_text(encoding="utf-8"))
    tasks = [t for t in data["tasks"] if not (live and t.get("simulated_only"))]
    with temporary_app() as (clients, setup):
        results = [run_task(task, clients, setup, live) for task in tasks]
    scores = {}
    for score in SCORES:
        checked = [r for r in results if score in r["problems"]]
        scores[score] = {"passed": sum(not r["problems"][score] for r in checked), "checked": len(checked)}
    return {
        "dataset": data["name"],
        "ai": f"{live.name} {live.model}" if live else "prepared answers",
        "live": live is not None,
        "date": datetime.now(timezone.utc).date().isoformat(),
        "scores": scores,
        "tasks": results,
    }


# ---- Report ----

def to_markdown(report: dict) -> str:
    passed = sum(t["passed"] for t in report["tasks"])
    lines = [
        "# Agent evaluation",
        "",
        f"Made by `python -m evaluation.agents{' --live' if report['live'] else ''}` on {report['date']}.",
        f"Tasks: {report['dataset']}. AI: {report['ai']}. **{passed} of {len(report['tasks'])} tasks passed.**",
        "",
        "This run used a real AI model, so results can vary." if report["live"] else
        "The AI answers are prepared, so this shows how the workflow behaves, not how good a real model is.",
        "",
        "| Score | Passed |",
        "|---|---|",
        *(f"| {SCORES[name]} | {s['passed']} of {s['checked']} |" for name, s in report["scores"].items()),
        "",
        "| Task | Goal | Agents | Outcome | Result |",
        "|---|---|---|---|---|",
        *(
            f"| `{t['id']}` | {t['goal']} | {' > '.join(t['route'])} | {t['outcome']} | {'pass' if t['passed'] else '**FAIL**'} |"
            for t in report["tasks"]
        ),
    ]
    failed = [(t["id"], name, text) for t in report["tasks"] for name, texts in t["problems"].items() for text in texts]
    if failed:
        lines += ["", "## Failed checks", "", *(f"- `{task}`, {name}: {text}" for task, name, text in failed)]
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate the agent workflow on a fixed set of support tasks.")
    parser.add_argument("--live", action="store_true", help="use your own AI provider (may cost money)")
    args = parser.parse_args()

    provider = None
    if args.live:
        try:
            with SessionLocal() as db:
                provider = get_ai_provider(db)
        except HTTPException as exc:
            print(f"No AI provider is ready: {exc.detail}")
            return 1
    report = evaluate(provider)

    path = REPORTS_DIR / ("agents-live.md" if args.live else "agents.md")
    path.write_text(to_markdown(report), encoding="utf-8")
    for task in report["tasks"]:
        print(f"{'pass' if task['passed'] else 'FAIL'}  {task['id']}: {task['outcome']}")
        for name, texts in task["problems"].items():
            for text in texts:
                print(f"      {name}: {text}")
    print()
    for name, score in report["scores"].items():
        print(f"{name:12} {score['passed']} of {score['checked']}")
    print(f"\nReport: {path}")
    return 0 if all(task["passed"] for task in report["tasks"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
