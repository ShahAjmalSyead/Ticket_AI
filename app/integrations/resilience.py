import logging
import time
from collections.abc import Callable

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage, ProviderTurn, ToolSpec

logger = logging.getLogger(__name__)


class ResilientProvider(AIProvider):
    """Wraps a provider with bounded retries and an optional fallback provider.

    Flow: try the primary up to (1 + max_retries) times, waiting longer between tries.
    Errors that trying again cannot fix (such as a wrong API key) are not retried.
    No retry starts once retry_budget_seconds have passed, but the fallback always gets one try.
    If every try fails and a fallback is set, try the fallback the same way.
    If that also fails, raise AIProviderError, which the API turns into a safe error.

    Timeouts are set on each provider client (see LLM_TIMEOUT_SECONDS), so one slow call
    cannot block a request for longer than that.
    """

    def __init__(
        self,
        primary: AIProvider,
        fallback: AIProvider | None = None,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        sleep: Callable[[float], None] = time.sleep,
        retry_budget_seconds: float | None = None,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.primary = primary
        self.fallback = fallback
        self.max_retries = max(0, max_retries)
        self.backoff_seconds = max(0.0, backoff_seconds)
        self._sleep = sleep
        self.retry_budget_seconds = retry_budget_seconds
        self._clock = clock
        self._started = 0.0
        self.name = primary.name
        self.model = primary.model
        self.label = primary.label
        # Filled in after each call: which provider actually answered, and how many calls were made.
        self.served_by: tuple[str, str] | None = None
        self.attempts = 0
        # The failed tries of the latest call, for tracing. Holds no prompt text and no key.
        self.failures: list[dict[str, str]] = []

    def chat(self, messages: list[ChatMessage], tools: list[ToolSpec]) -> ProviderTurn:
        self.failures = []
        self.served_by = None
        self._started = self._clock()
        try:
            turn = self._call_with_retries(self.primary, messages, tools)
            self.served_by = (self.primary.name, self.primary.model)
            return turn
        except AIProviderError:
            if self.fallback is None:
                raise

        logger.warning("Primary provider %s failed. Trying fallback %s.", self.primary.name, self.fallback.name)
        turn = self._call_with_retries(self.fallback, messages, tools)
        self.served_by = (self.fallback.name, self.fallback.model)
        return turn

    def _out_of_time(self) -> bool:
        budget = self.retry_budget_seconds
        return budget is not None and self._clock() - self._started >= budget

    def _call_with_retries(
        self, provider: AIProvider, messages: list[ChatMessage], tools: list[ToolSpec]
    ) -> ProviderTurn:
        last_error: AIProviderError | None = None
        for attempt in range(self.max_retries + 1):
            self.attempts += 1
            try:
                return provider.chat(messages, tools)
            except AIProviderError as exc:
                last_error = exc
                self.failures.append({"provider": provider.name, "model": provider.model, "error": str(exc)})
                logger.warning(
                    "Provider %s attempt %d of %d failed.",
                    provider.name,
                    attempt + 1,
                    self.max_retries + 1,
                )
                if not exc.retryable or self._out_of_time():
                    break
                if attempt < self.max_retries:
                    self._sleep(self.backoff_seconds * (2**attempt))
        assert last_error is not None
        raise last_error
