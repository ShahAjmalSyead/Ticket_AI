"""The tool functions. Each one calls the FastAPI application; none of them touch the database.

Write tools check the workflow run first: the support agent must have approved this exact change
(same action, same ticket, same value). Without that approval the tool refuses, even if called directly.
"""

import functools
from typing import Annotated, Any, Callable, Literal, TypeVar

from pydantic import Field

from support_mcp.backend import BackendClient, BackendError

TicketStatus = Literal["Open", "In Progress", "Under Review", "Needs Information", "Resolved", "Closed"]
RunId = Annotated[str, Field(min_length=32, max_length=32, description="The workflow run ID")]

F = TypeVar("F", bound=Callable[..., Any])


class ToolFailure(Exception):
    """A tool could not do what was asked. The message says why, in words the workflow can record."""

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = message
        super().__init__(f"{code}: {message}")


def _translate_backend_errors(method: F) -> F:
    @functools.wraps(method)
    def wrapper(self, *args, **kwargs):
        try:
            return method(self, *args, **kwargs)
        except BackendError as exc:
            raise ToolFailure(f"backend_{exc.status_code}", exc.detail or "The support system refused the request")

    return wrapper  # type: ignore[return-value]


class SupportTools:
    def __init__(self, backend: BackendClient):
        self.backend = backend

    # ---- Read-only tools ----

    @_translate_backend_errors
    def get_ticket(self, ticket_id: Annotated[int, Field(ge=1)]) -> dict:
        """Read one ticket, including its status and AI analysis."""
        return self.backend.request("GET", f"/api/tickets/{ticket_id}")

    @_translate_backend_errors
    def list_tickets(
        self,
        escalated: bool | None = None,
        limit: Annotated[int, Field(ge=1, le=100)] = 50,
    ) -> list[dict]:
        """List tickets. Pass escalated=true to list only tickets waiting for a person."""
        params = {} if escalated is None else {"escalated": str(escalated).lower()}
        tickets = self.backend.request("GET", "/api/tickets", params=params)
        return tickets[:limit]

    @_translate_backend_errors
    def search_knowledge_base(
        self,
        query: Annotated[str, Field(min_length=1, max_length=500)],
        top_k: Annotated[int, Field(ge=1, le=10)] = 4,
    ) -> dict:
        """Search the knowledge base and return the best matching passages."""
        return self.backend.request("POST", "/api/knowledge/search", json={"query": query, "top_k": top_k})

    @_translate_backend_errors
    def get_ticket_history(self, ticket_id: Annotated[int, Field(ge=1)]) -> dict:
        """Show the workflow runs and internal notes on a ticket."""
        return self.backend.request("GET", f"/api/tickets/{ticket_id}/history")

    # ---- Write tools: each one needs an approved change in a workflow run ----

    @_translate_backend_errors
    def update_ticket_status(
        self,
        ticket_id: Annotated[int, Field(ge=1)],
        status: TicketStatus,
        run_id: RunId,
    ) -> dict:
        """Change a ticket's status to a value that a support agent approved in a workflow run."""
        self._require_approved(run_id, "set_status", ticket_id, status)
        return self.backend.request("PATCH", f"/api/tickets/{ticket_id}", json={"status": status})

    @_translate_backend_errors
    def add_internal_note(
        self,
        ticket_id: Annotated[int, Field(ge=1)],
        text: Annotated[str, Field(min_length=1, max_length=2000)],
        run_id: RunId,
        idempotency_key: Annotated[str, Field(min_length=1, max_length=100)],
    ) -> dict:
        """Add an internal note that a support agent approved in a workflow run. Customers never see it."""
        self._require_approved(run_id, "add_internal_note", ticket_id, text)
        return self.backend.request(
            "POST",
            f"/api/tickets/{ticket_id}/notes",
            json={"text": text, "idempotency_key": idempotency_key, "run_id": run_id},
        )

    def _require_approved(self, run_id: str, action: str, ticket_id: int, value: str) -> None:
        try:
            run = self.backend.request("GET", f"/api/workflows/{run_id}")
        except BackendError as exc:
            if exc.status_code == 404:
                raise ToolFailure("unknown_run", "There is no workflow run with that ID")
            raise
        decision = run.get("decision") or {}
        if decision.get("decision") != "approve":
            raise ToolFailure("not_approved", "A support agent has not approved this workflow run")
        if run.get("ticket_id") != ticket_id:
            raise ToolFailure("wrong_ticket", "This workflow run was for a different ticket")
        for proposal in run.get("proposed_actions", []):
            if (
                proposal.get("action") == action
                and proposal.get("ticket_id") == ticket_id
                and proposal.get("value") == value
            ):
                return
        raise ToolFailure("not_in_plan", "This change was not in the plan that was approved")
