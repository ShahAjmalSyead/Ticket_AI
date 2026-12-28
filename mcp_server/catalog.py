"""The MCP tools: their names, purposes and rules. The server and the workflow client both read this list.

Read-only tools never change anything. Write tools change a ticket, and they refuse to run unless a
support agent has approved that exact change in a workflow run (see tools.py).
"""

from dataclasses import dataclass


@dataclass(frozen=True)
class ToolSpec:
    name: str
    purpose: str
    read_only: bool
    requires_approval: bool
    # Whether a failed call may be sent again. Only safe for reads, for changes that repeat harmlessly,
    # and for notes that carry an idempotency key (the app adds each one only once).
    retryable: bool
    role: str = "support_agent"  # the role the service account needs, enforced by the support system


CATALOG: tuple[ToolSpec, ...] = (
    ToolSpec(
        name="get_ticket",
        purpose="Read one ticket, including its status and AI analysis.",
        read_only=True,
        requires_approval=False,
        retryable=True,
    ),
    ToolSpec(
        name="list_tickets",
        purpose="List tickets. Pass escalated=true to list only tickets waiting for a person.",
        read_only=True,
        requires_approval=False,
        retryable=True,
    ),
    ToolSpec(
        name="search_knowledge_base",
        purpose="Search the knowledge base and return the best matching passages.",
        read_only=True,
        requires_approval=False,
        retryable=True,
    ),
    ToolSpec(
        name="get_ticket_history",
        purpose="Show the workflow runs and internal notes on a ticket.",
        read_only=True,
        requires_approval=False,
        retryable=True,
    ),
    ToolSpec(
        name="update_ticket_status",
        purpose="Change a ticket's status to a value that a support agent approved in a workflow run.",
        read_only=False,
        requires_approval=True,
        retryable=True,  # setting the same status twice leaves the same result
    ),
    ToolSpec(
        name="add_internal_note",
        purpose="Add an internal note that a support agent approved in a workflow run. Customers never see it.",
        read_only=False,
        requires_approval=True,
        retryable=True,  # safe to repeat: the app stores each idempotency key once
    ),
)

BY_NAME = {tool.name: tool for tool in CATALOG}

# The tools the workflow's execution step may call. Reads are for the research agent.
EXECUTION_TOOLS = frozenset({"update_ticket_status", "add_internal_note"})
RESEARCH_TOOLS = frozenset({"search_knowledge_base", "get_ticket"})
