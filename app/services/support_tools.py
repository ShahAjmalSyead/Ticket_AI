from app.integrations.base import ToolSpec
from app.repositories.ticket_repository import TicketRepository

LOOKUP_TICKET = ToolSpec(
    name="lookup_ticket",
    description=(
        "Look up an existing support ticket by its numeric ID. "
        "Returns its subject, status, category, priority and summary."
    ),
    parameters={
        "type": "object",
        "properties": {
            "ticket_id": {"type": "integer", "description": "The ticket number to look up"},
        },
        "required": ["ticket_id"],
    },
)


class SupportToolExecutor:
    """Runs the support tools against the database. Only the AI service calls this."""

    def __init__(self, repo: TicketRepository):
        self.repo = repo

    def __call__(self, name: str, arguments: dict) -> dict:
        if name != LOOKUP_TICKET.name:
            return {"error": f"Unknown tool: {name}"}

        ticket_id = arguments.get("ticket_id")
        # bool is a subclass of int in Python, so exclude it explicitly.
        if not isinstance(ticket_id, int) or isinstance(ticket_id, bool):
            return {"error": "ticket_id must be a whole number"}

        ticket = self.repo.get_by_id(ticket_id)
        if ticket is None:
            return {"error": f"Ticket {ticket_id} not found"}

        # Only the fields the AI needs. The customer's name and email are left out.
        return {
            "id": ticket.id,
            "subject": ticket.subject,
            "status": ticket.status.value,
            "category": ticket.category,
            "priority": ticket.priority,
            "summary": ticket.summary,
        }
