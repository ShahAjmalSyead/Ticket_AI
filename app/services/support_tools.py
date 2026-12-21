from app.integrations.base import ToolSpec
from app.repositories.ticket_repository import TicketRepository
from app.services.tracing import Trace

# How many passages search_knowledge returns, and how much of each.
SEARCH_RESULTS = 3
EXCERPT_CHARS = 600
CATEGORIES = ["Technical", "Billing", "Account", "General"]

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


SEARCH_KNOWLEDGE = ToolSpec(
    name="search_knowledge",
    description=(
        "Search the support knowledge base (FAQs, policies, troubleshooting guides, "
        "product docs) for passages relevant to the customer's issue. "
        "Returns the best matching passages with their source document."
    ),
    parameters={
        "type": "object",
        "properties": {
            "query": {"type": "string", "description": "What to look for, in plain words"},
            "category": {
                "type": "string",
                "enum": CATEGORIES,
                "description": "Optional: only search documents in this category",
            },
        },
        "required": ["query"],
    },
)


class SupportToolExecutor:
    """Runs the support tools. Only the AI service calls this.

    search_knowledge is available only when a retriever is given.
    """

    def __init__(self, repo: TicketRepository, retriever=None):
        self.repo = repo
        self.retriever = retriever
        self.trace = Trace(operation="tools")  # replaced by the trace of the request being handled

    def __call__(self, name: str, arguments: dict) -> dict:
        if name == LOOKUP_TICKET.name:
            return self._lookup_ticket(arguments)
        if name == SEARCH_KNOWLEDGE.name and self.retriever is not None:
            return self._search_knowledge(arguments)
        return {"error": f"Unknown tool: {name}"}

    def _search_knowledge(self, arguments: dict) -> dict:
        query = arguments.get("query")
        if not isinstance(query, str) or not query.strip():
            return {"error": "query must be a non-empty string"}
        if len(query) > 2000:
            return {"error": "query is too long"}
        category = arguments.get("category")
        if category is not None and category not in CATEGORIES:
            return {"error": f"category must be one of {', '.join(CATEGORIES)}"}

        result, passages = self.trace.search(
            self.retriever, query.strip(), top_k=SEARCH_RESULTS, category=category
        )
        for passage in passages:
            passage["shown_to_model"] = True
        return {
            "results": [
                {
                    "title": c.title,
                    "filename": c.filename,
                    "document_type": c.document_type,
                    "category": c.category,
                    "excerpt": c.content[:EXCERPT_CHARS],
                }
                for c in result.candidates
            ]
        }

    def _lookup_ticket(self, arguments: dict) -> dict:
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
