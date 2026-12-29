import logging
import time
from collections.abc import Callable

from google import genai
from google.genai import errors, types

from app.core.exceptions import AIProviderError
from app.integrations.errors import request_error

logger = logging.getLogger(__name__)

MAX_QUERY_CHARS = 8000  # the model reads at most 8,192 tokens
MAX_BATCH = 100  # texts in one request
# A person is waiting for a search, and it still works by keywords, so it gives up sooner than an upload.
QUERY_TIMEOUT_SECONDS = 8.0
QUERY_BUDGET_SECONDS = 10.0
RATE_LIMIT_WAIT_SECONDS = 5.0  # a "too many requests" answer needs longer than other errors


class GeminiEmbedder:
    """Embeddings from a Gemini model. Google recommends a different text format for questions and documents."""

    label = "Gemini embeddings"

    def __init__(
        self,
        api_key: str,
        model: str = "gemini-embedding-2",
        dimensions: int = 768,
        min_similarity: float = 0.56,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
        backoff_seconds: float = 0.5,
        retry_budget_seconds: float = 45.0,
        client: genai.Client | None = None,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.name = model
        self.dimensions = dimensions
        self.min_similarity = min_similarity
        self.timeout_seconds = timeout_seconds
        self.max_retries = max(0, max_retries)
        self.backoff_seconds = backoff_seconds
        self.retry_budget_seconds = retry_budget_seconds
        self._api_key = api_key  # private, so it is never printed by mistake
        self._client = client
        self._sleep = sleep
        self._clock = clock

    def embed_documents(self, title: str, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for start in range(0, len(texts), MAX_BATCH):
            batch = [f"title: {title or 'none'} | text: {text}" for text in texts[start : start + MAX_BATCH]]
            vectors += self._embed(batch, self.timeout_seconds, self.retry_budget_seconds)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        query = f"task: search result | query: {text[:MAX_QUERY_CHARS]}"
        return self._embed([query], min(self.timeout_seconds, QUERY_TIMEOUT_SECONDS), QUERY_BUDGET_SECONDS)[0]

    def _embed(self, texts: list[str], timeout: float, budget: float) -> list[list[float]]:
        """One request, tried again after a temporary error while the time budget allows it."""
        started = self._clock()
        attempt = 0
        while True:
            try:
                return self._request(texts, timeout)
            except AIProviderError as exc:
                wait = self.backoff_seconds * 2**attempt
                if getattr(exc.__cause__, "code", None) == 429:
                    wait = max(wait, RATE_LIMIT_WAIT_SECONDS * (attempt + 1))
                out_of_time = self._clock() - started + wait >= budget
                if not exc.retryable or attempt >= self.max_retries or out_of_time:
                    raise
                attempt += 1
                self._sleep(wait)

    def _request(self, texts: list[str], timeout: float) -> list[list[float]]:
        if self._client is None:
            if not self._api_key:
                raise AIProviderError("GEMINI_API_KEY is not set. It is needed for embeddings.", retryable=False)
            self._client = genai.Client(api_key=self._api_key)
        try:
            response = self._client.models.embed_content(
                model=self.name,
                # One Content per text. A plain list of strings would become a single, combined vector.
                contents=[types.Content(parts=[types.Part(text=text)]) for text in texts],
                config=types.EmbedContentConfig(
                    output_dimensionality=self.dimensions,
                    http_options=types.HttpOptions(timeout=int(timeout * 1000)),
                ),
            )
        except Exception as exc:
            # Log the error type and status only: the message could echo document text.
            status = exc.code if isinstance(exc, errors.APIError) else None
            logger.error("%s request failed: %s (status %s)", self.label, type(exc).__name__, status)
            error = request_error(self.label, self.name, exc, status, str(exc))
            if "tool calling" in str(error):  # that explanation is about chat models
                error = AIProviderError(f"{self.label} did not accept the text.", retryable=False)
            raise error from exc
        vectors = [list(embedding.values or []) for embedding in response.embeddings or []]
        if len(vectors) != len(texts) or any(len(vector) != self.dimensions for vector in vectors):
            raise AIProviderError(f"{self.label} returned vectors of an unexpected number or size")
        return vectors
