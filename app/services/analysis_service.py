from app.core.exceptions import TicketNotFoundError
from app.integrations.base import AIProvider
from app.models.ticket import Ticket
from app.repositories.ticket_repository import TicketRepository


class AnalysisService:
    def __init__(self, repo: TicketRepository, provider: AIProvider):
        self.repo = repo
        self.provider = provider

    def analyze_ticket(self, ticket_id: int) -> Ticket:
        ticket = self.repo.get_by_id(ticket_id)
        if ticket is None:
            raise TicketNotFoundError(ticket_id)

        # If the AI call fails, this raises before anything is changed,
        # so the old analysis (if any) is kept.
        result = self.provider.analyze_ticket(ticket.subject, ticket.description)

        ticket.category = result.category
        ticket.priority = result.priority
        ticket.sentiment = result.sentiment
        ticket.summary = result.summary
        ticket.requires_escalation = result.requires_escalation
        ticket.suggested_response = result.suggested_response
        return self.repo.save(ticket)
