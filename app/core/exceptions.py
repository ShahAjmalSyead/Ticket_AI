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


class KnowledgeDocumentNotFoundError(Exception):
    """Raised when a knowledge document ID does not exist."""

    def __init__(self, document_id: int):
        self.document_id = document_id
        super().__init__(f"Knowledge document {document_id} not found")


class UnsupportedFileTypeError(Exception):
    """Raised when an uploaded file is not PDF, TXT or Markdown."""


class FileTooLargeError(Exception):
    """Raised when an uploaded file is bigger than the allowed size."""


class InvalidDocumentError(Exception):
    """Raised when a file is empty, unreadable, or has no text."""


class ProviderNotConfiguredError(Exception):
    """Raised when the chosen AI provider is unknown or missing its API key."""


class RateLimitExceededError(Exception):
    """Raised when a client sends more requests than the limit allows."""

    def __init__(self, retry_after_seconds: int):
        self.retry_after_seconds = retry_after_seconds
        super().__init__(f"Too many requests. Try again in {retry_after_seconds} seconds.")
