"""The support chatbot: an AI that answers questions about tickets and the knowledge base.

What it can see is decided by the tools below, not by the prompt. Every tool uses the signed-in person's
own permissions, so the AI can never read more than that person could open on the website. It cannot
change anything either: it prepares a change, and the person confirms it on the page.
"""

from app.core.exceptions import TicketNotFoundError
from app.core.redaction import redact
from app.integrations.base import AIProvider, ChatMessage, ToolSpec
from app.models.ticket import Ticket, TicketStatus
from app.models.user import User
from app.repositories.activity_repository import ActivityRepository
from app.repositories.note_repository import NoteRepository
from app.repositories.trace_repository import TraceRepository
from app.repositories.workflow_repository import WorkflowRunRepository
from app.schemas.chat import MAX_TURN_LENGTH, ChatProposal, ChatResponse, ChatTurn
from app.services.llm_service import TicketAIService
from app.services.prompts import SUPPORT_CHAT_CUSTOMER, SUPPORT_CHAT_STAFF, get_prompt
from app.services.support_tools import EXCERPT_CHARS, SEARCH_RESULTS
from app.services.ticket_service import TicketService
from app.services.tracing import Trace

# Policies, troubleshooting guides and resolved tickets are written for staff, so customers never get them.
CUSTOMER_DOCUMENT_TYPES = ("FAQ", "Product Doc")
MAX_TICKETS = 20
MAX_TEXT = 1000  # characters of a description, message or note that are given to the AI
RECENT = 5  # how many messages, notes and runs of a ticket are given to the AI

_TICKET_ID = {"ticket_id": {"type": "integer", "description": "The ticket number"}}


def _tool(name: str, description: str, properties: dict | None = None) -> ToolSpec:
    properties = properties or {}
    parameters = {"type": "object", "properties": properties, "required": list(properties)}
    return ToolSpec(name=name, description=description, parameters=parameters)


def _text(description: str) -> dict:
    return {"type": "string", "description": description}


SHARED_TOOLS = [
    _tool("list_tickets", "List the newest tickets this person may open, with number, subject and status."),
    _tool("get_ticket", "Read one ticket: status, description and latest messages.", _TICKET_ID),
    _tool("search_help", "Search the help documents.", {"query": _text("What to look for, in plain words")}),
]
CUSTOMER_TOOLS = [
    *SHARED_TOOLS,
    _tool(
        "prepare_new_ticket",
        "Prepare a new support ticket. The customer sees it and has to confirm it.",
        {"subject": _text("A short title"), "description": _text("The problem, in the customer's words")},
    ),
    _tool(
        "prepare_message",
        "Prepare a message from the customer to support on an existing ticket. The customer has to confirm it.",
        {**_TICKET_ID, "text": _text("The message")},
    ),
]
STAFF_TOOLS = [
    *SHARED_TOOLS,
    _tool(
        "prepare_status_change",
        "Prepare a new status for a ticket. The staff member has to confirm it.",
        {**_TICKET_ID, "status": {"type": "string", "enum": [s.value for s in TicketStatus]}},
    ),
    _tool(
        "prepare_internal_note",
        "Prepare an internal note on a ticket. The staff member has to confirm it.",
        {**_TICKET_ID, "text": _text("The note")},
    ),
]


class ChatTools:
    """Runs the tools for one answer, as one signed-in person."""

    def __init__(self, user: User, tickets: TicketService, retriever, trace: Trace):
        self.user = user
        self.tickets = tickets
        self.db = tickets.repo.db
        self.retriever = retriever
        self.trace = trace
        self.specs = STAFF_TOOLS if user.is_staff else CUSTOMER_TOOLS
        self.sources: list[str] = []
        self.proposal: ChatProposal | None = None

    def __call__(self, name: str, arguments: dict) -> dict:
        # The specs of the other role are never offered, and are refused here if the AI asks anyway.
        if name not in {spec.name for spec in self.specs}:
            return {"error": f"Unknown tool: {name}"}
        try:
            return getattr(self, f"_{name}")(arguments)
        except TicketNotFoundError as exc:
            return {"error": str(exc)}
        except ValueError as exc:  # an argument the AI got wrong; it can correct it
            return {"error": str(exc)}

    # ---- Reading ----

    def _list_tickets(self, arguments: dict) -> dict:
        tickets = self.tickets.list_for(self.user)
        newest = sorted(tickets, key=lambda t: t.id, reverse=True)[:MAX_TICKETS]
        return {"total": len(tickets), "tickets": [self._summary(t) for t in newest]}

    def _get_ticket(self, arguments: dict) -> dict:
        ticket = self._ticket(arguments)
        messages = ActivityRepository(self.db).messages(ticket.id)[-RECENT:]
        result = {
            **self._summary(ticket),
            "description": redact(ticket.description, MAX_TEXT),
            "messages": [
                {"from": "support" if m.from_staff else "customer", "text": redact(m.body, MAX_TEXT)} for m in messages
            ],
        }
        if self.user.is_staff:
            notes = NoteRepository(self.db).for_ticket(ticket.id)[-RECENT:]
            runs = WorkflowRunRepository(self.db).for_ticket(ticket.id)[-RECENT:]
            result["internal_notes"] = [redact(note.text, MAX_TEXT) for note in notes]
            result["agent_runs"] = [{"status": run.current_status, "reason": run.stop_reason} for run in runs]
        return result

    def _summary(self, ticket: Ticket) -> dict:
        """Without the customer's name and email, which the AI does not need."""
        summary = {"id": ticket.id, "subject": redact(ticket.subject), "status": ticket.status.value}
        if self.user.is_staff:
            summary.update(
                category=ticket.category, priority=ticket.priority, escalated=ticket.escalated_at is not None
            )
        return summary

    def _search_help(self, arguments: dict) -> dict:
        query = _required_text(arguments, "query", 500)
        types = (None,) if self.user.is_staff else CUSTOMER_DOCUMENT_TYPES
        found = []
        for document_type in types:
            result, _ = self.trace.search(self.retriever, query, top_k=SEARCH_RESULTS, document_type=document_type)
            found += [c for c in result.candidates if c.matched_terms > 0]
        found = sorted(found, key=lambda c: -c.rerank_score)[:SEARCH_RESULTS]
        self.sources += [c.title for c in found if c.title not in self.sources]
        return {"results": [{"title": c.title, "text": c.content[:EXCERPT_CHARS]} for c in found]}

    # ---- Preparing a change. The website makes it, with the person's own sign-in, after they confirm. ----

    def _prepare_new_ticket(self, arguments: dict) -> dict:
        return self._propose(
            action="create_ticket",
            subject=_required_text(arguments, "subject", 200),
            text=_required_text(arguments, "description", 5000),
        )

    def _prepare_message(self, arguments: dict) -> dict:
        ticket = self._ticket(arguments)
        if ticket.status == TicketStatus.CLOSED:
            raise ValueError("This ticket is closed. Prepare a new ticket instead.")
        return self._propose(
            action="send_message", ticket_id=ticket.id, text=_required_text(arguments, "text", 5000)
        )

    def _prepare_status_change(self, arguments: dict) -> dict:
        allowed = [s.value for s in TicketStatus]
        if arguments.get("status") not in allowed:
            raise ValueError(f"status must be one of {', '.join(allowed)}")
        return self._propose(action="set_status", ticket_id=self._ticket(arguments).id, status=arguments["status"])

    def _prepare_internal_note(self, arguments: dict) -> dict:
        return self._propose(
            action="add_note", ticket_id=self._ticket(arguments).id, text=_required_text(arguments, "text", 2000)
        )

    def _propose(self, **proposal) -> dict:
        if self.proposal is not None:
            raise ValueError("Only one change can be prepared in one answer")
        self.proposal = ChatProposal(**proposal)
        return {"result": "Shown to the person, who still has to confirm it. It has NOT been done yet."}

    def _ticket(self, arguments: dict) -> Ticket:
        ticket_id = arguments.get("ticket_id")
        if isinstance(ticket_id, float) and ticket_id.is_integer():
            ticket_id = int(ticket_id)  # some providers send every number as a decimal
        if not isinstance(ticket_id, int) or isinstance(ticket_id, bool):
            raise ValueError("ticket_id must be a whole number")
        return self.tickets.get_for(self.user, ticket_id)


def _required_text(arguments: dict, name: str, limit: int) -> str:
    value = arguments.get(name)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{name} must be a non-empty text")
    if len(value) > limit:
        raise ValueError(f"{name} can have at most {limit} characters")
    return value.strip()


class ChatService:
    def __init__(
        self, provider: AIProvider, tickets: TicketService, retriever, traces: TraceRepository, pricing: dict
    ):
        self.provider = provider
        self.tickets = tickets
        self.retriever = retriever
        self.traces = traces
        self.pricing = pricing

    def answer(self, user: User, message: str, history: list[ChatTurn]) -> ChatResponse:
        prompt = get_prompt(SUPPORT_CHAT_STAFF if user.is_staff else SUPPORT_CHAT_CUSTOMER)
        trace = Trace(operation="chat", pricing=self.pricing, prompt_version=prompt.label)
        tools = ChatTools(user, self.tickets, self.retriever, trace)
        turns = [ChatMessage(role=t.role, content=redact(t.text, MAX_TURN_LENGTH)) for t in history]
        while turns and turns[0].role != "user":
            turns.pop(0)  # providers want the person to speak first
        turns.append(ChatMessage(role="user", content=redact(message, MAX_TURN_LENGTH)))
        turns[0].content = f"{prompt.text}\n\nThe person writes:\n{turns[0].content}"
        try:
            reply = TicketAIService(self.provider, tools.specs, tools).converse(turns, trace)
        except Exception as exc:
            trace.fail(exc)
            raise
        finally:
            self.traces.add_safely(trace.to_record())
        return ChatResponse(reply=reply, sources=tools.sources, proposal=tools.proposal)
