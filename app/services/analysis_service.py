from app.core.exceptions import TicketNotFoundError
from app.integrations.base import AIProvider
from app.models.ticket import Ticket
from app.repositories.ticket_repository import TicketRepository
from app.repositories.trace_repository import TraceRepository
from app.services.llm_service import TicketAIService
from app.services.support_tools import LOOKUP_TICKET, SEARCH_KNOWLEDGE, SupportToolExecutor
from app.services.tracing import Trace


CRITICAL_REASON = "The AI rated this ticket Critical."
AI_REASON = "The AI recommends that a person handles this ticket."


class AnalysisService:
    def __init__(
        self,
        repo: TicketRepository,
        provider: AIProvider,
        retriever=None,
        traces: TraceRepository | None = None,
        pricing: dict | None = None,
    ):
        """Give a retriever to let the AI search the knowledge base, and traces to record each analysis."""
        self.repo = repo
        self.traces = traces
        self.pricing = pricing or {}
        self.executor = SupportToolExecutor(repo, retriever)
        tools = [LOOKUP_TICKET] + ([SEARCH_KNOWLEDGE] if retriever is not None else [])
        self.ai = TicketAIService(
            provider,
            tools=tools,
            executor=self.executor,
        )

    def analyze_ticket(self, ticket_id: int) -> Ticket:
        ticket = self.repo.get_by_id(ticket_id)
        if ticket is None:
            raise TicketNotFoundError(ticket_id)

        trace = Trace(operation="analyze", ticket_id=ticket_id, pricing=self.pricing)
        self.executor.trace = trace
        try:
            return self._analyze(ticket, trace)
        except Exception as exc:
            trace.fail(exc)
            raise
        finally:
            if self.traces is not None:
                self.traces.add_safely(trace.to_record())

    def _analyze(self, ticket: Ticket, trace: Trace) -> Ticket:
        # If the AI call fails, this raises before anything is changed,
        # so the old analysis (if any) is kept.
        result = self.ai.analyze(ticket.subject, ticket.description, trace)

        ticket.category = result.category
        ticket.priority = result.priority
        ticket.sentiment = result.sentiment
        ticket.summary = result.summary
        # A critical ticket always goes to a person, even if the AI does not ask for it.
        critical = result.priority == "Critical"
        ticket.requires_escalation = result.requires_escalation or critical
        if ticket.requires_escalation:
            ticket.escalate(CRITICAL_REASON if critical else AI_REASON)
        ticket.suggested_response = result.suggested_response
        return self.repo.save(ticket)
