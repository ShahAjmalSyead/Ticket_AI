class WorkflowRunNotFoundError(Exception):
    """Raised when a workflow run ID does not exist."""

    def __init__(self, run_id: str):
        super().__init__(f"Workflow run {run_id} not found")


class WorkflowNotFinishedError(Exception):
    def __init__(self):
        super().__init__("This workflow run has no report yet, because it is not finished")


class ApprovalNotFoundError(Exception):
    def __init__(self, approval_id: int):
        super().__init__(f"Approval {approval_id} not found")


class WorkflowNotAwaitingDecisionError(Exception):
    """Raised when someone decides on a run that is not waiting for approval."""

    def __init__(self, run_id: str, status: str):
        super().__init__(f"Workflow run {run_id} is {status}, not waiting for a decision")


class WorkflowBusyError(Exception):
    """Raised when a request would start work that another request is already doing."""

    def __init__(self):
        super().__init__("The agents are already working on this ticket. Wait until they are finished.")


class WorkflowCannotContinueError(Exception):
    """Raised when someone continues a run that was not cut short, or that trying again cannot fix."""

    def __init__(self):
        super().__init__("This run cannot be continued. Start a new one instead.")


class WorkflowPlanChangedError(Exception):
    """Raised when someone decides on a plan that is no longer the current one."""

    def __init__(self):
        super().__init__("The plan has changed since you opened it. Read the new plan, then decide.")


class TooManyPlanChangesError(Exception):
    """Raised when changes were already requested as often as a run allows."""

    def __init__(self, limit: int):
        super().__init__(f"Changes were already requested {limit} times. Approve or reject this plan.")


class TicketClosedError(Exception):
    """Raised when someone writes to the customer on a closed ticket."""

    def __init__(self):
        super().__init__("This ticket is closed")


class EmailAlreadyRegisteredError(Exception):
    """Raised when someone signs up with an email address that already has an account."""


class InvalidCredentialsError(Exception):
    """Raised for a wrong email or password. The message never says which one was wrong."""


class TicketNotFoundError(Exception):
    """Raised when a ticket ID does not exist in the database."""

    def __init__(self, ticket_id: int):
        self.ticket_id = ticket_id
        super().__init__(f"Ticket {ticket_id} not found")


class TicketAlreadyAcceptedError(Exception):
    """Raised when an agent accepts a ticket for the second time."""

    def __init__(self, ticket_id: int):
        super().__init__(f"Ticket {ticket_id} is already accepted")


class UserNotFoundError(Exception):
    """Raised when an account ID does not exist."""

    def __init__(self, user_id: int):
        super().__init__(f"Account {user_id} not found")


class AgentNotAvailableError(Exception):
    """Raised when a ticket is assigned to an account that is not an active support agent."""

    def __init__(self):
        super().__init__("Choose an active support agent")


class AccountChangeRefusedError(Exception):
    """Raised when an account change would lock someone out or break a service."""


class WrongLoginOptionError(Exception):
    """Raised when a customer uses the staff login, or staff use the customer login."""


class AIProviderError(Exception):
    """Raised when the AI provider fails or returns an unusable response.

    retryable is False when trying again cannot help, for example with a wrong API key.
    """

    def __init__(self, message: str = "", retryable: bool = True):
        self.retryable = retryable
        super().__init__(message)


class LLMConfigNotFoundError(Exception):
    """Raised when a saved AI model configuration ID does not exist."""

    def __init__(self, config_id: int):
        self.config_id = config_id
        super().__init__(f"LLM configuration {config_id} not found")


class LLMConfigConflictError(Exception):
    """Raised when a saved configuration cannot be changed as requested (duplicate name, or deleting the active one)."""


class LLMConfigInvalidError(Exception):
    """Raised when provider or model settings are incomplete or do not fit together."""


class LLMProviderNotFoundError(Exception):
    """Raised when an AI provider ID does not exist."""

    def __init__(self, provider_id: int):
        super().__init__(f"AI provider {provider_id} not found")


class EmptyKnowledgeBaseError(Exception):
    """An evaluation was started with no documents to search."""

    def __init__(self):
        super().__init__("The knowledge base is empty. Upload documents before running an evaluation")


class KnowledgeDocumentNotFoundError(Exception):
    """Raised when a knowledge document ID does not exist."""

    def __init__(self, document_id: int):
        self.document_id = document_id
        super().__init__(f"Knowledge document {document_id} not found")


class DuplicateDocumentError(Exception):
    """Raised when the knowledge base already has a document with the same text."""

    def __init__(self, title: str):
        super().__init__(f"This document is already in the knowledge base, as '{title}'")


class VectorStoreError(Exception):
    """Raised when ChromaDB, the vector database, cannot be opened or does not answer."""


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


class ReplyNotFoundError(Exception):
    """Raised when a reply draft does not exist for the given ticket."""

    def __init__(self, reply_id: int):
        super().__init__(f"Reply draft {reply_id} not found")


class ReplyNotPendingError(Exception):
    """Raised when a reply draft was already reviewed or replaced."""

    def __init__(self, reply_id: int, status: str):
        super().__init__(f"Reply draft {reply_id} is already {status}")


class ReplyNotApprovableError(Exception):
    """Raised when the text to approve is not a real reply."""
