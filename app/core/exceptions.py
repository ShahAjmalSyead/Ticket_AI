class TicketNotFoundError(Exception):
    """Raised when a ticket ID does not exist in the database."""

    def __init__(self, ticket_id: int):
        self.ticket_id = ticket_id
        super().__init__(f"Ticket {ticket_id} not found")


class AIProviderError(Exception):
    """Raised when the AI provider fails or returns an unusable response."""


class ProviderNotConfiguredError(Exception):
    """Raised when the chosen AI provider is unknown or missing its API key."""
