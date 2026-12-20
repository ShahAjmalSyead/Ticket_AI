class TicketNotFoundError(Exception):
    """Raised when a ticket ID does not exist in the database."""

    def __init__(self, ticket_id: int):
        self.ticket_id = ticket_id
        super().__init__(f"Ticket {ticket_id} not found")


class AIProviderError(Exception):
    """Raised when the AI provider fails or returns an unusable response."""


class LLMConfigNotFoundError(Exception):
    """Raised when a saved AI model configuration ID does not exist."""

    def __init__(self, config_id: int):
        self.config_id = config_id
        super().__init__(f"LLM configuration {config_id} not found")


class LLMConfigConflictError(Exception):
    """Raised when a saved configuration cannot be changed as requested (duplicate name, or deleting the active one)."""


class ProviderNotConfiguredError(Exception):
    """Raised when the chosen AI provider is unknown or missing its API key."""
