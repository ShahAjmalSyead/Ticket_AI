import httpx
import pytest

from app.core.config import Settings
from app.core.exceptions import AIProviderError, ProviderNotConfiguredError, RateLimitExceededError
from app.integrations.base import ChatMessage
from app.integrations.factory import wrap_with_resilience
from app.integrations.openai_client import OpenAIProvider
from app.integrations.resilience import ResilientProvider
from app.services.cache import MemoryCache, bump_index_version, get_index_version
from app.services.rate_limit import SlidingWindowRateLimiter
from app.services.tracing import Trace, estimate_cost, parse_pricing
from tests.helpers import ScriptedProvider

MESSAGES = [ChatMessage(role="user", content="hi")]


class Clock:
    def __init__(self, now=0.0):
        self.now = now

    def __call__(self):
        return self.now


def no_sleep(_seconds):
    return None


# ---- Retries and fallback ----

def test_transient_failures_are_retried_then_succeed():
    primary = ScriptedProvider([AIProviderError("boom"), AIProviderError("boom"), "ok"])
    waits = []
    provider = ResilientProvider(primary, max_retries=2, backoff_seconds=0.5, sleep=waits.append)

    turn = provider.chat(MESSAGES, [])

    assert turn.text == "ok"
    assert provider.served_by == ("scripted", "scripted-model")
    assert provider.attempts == 3
    assert waits == [0.5, 1.0]  # waits grow each time


def test_fallback_answers_when_the_primary_keeps_failing():
    primary = ScriptedProvider([AIProviderError("down")])
    fallback = ScriptedProvider(["from fallback"])
    fallback.name = "backup"
    fallback.model = "backup-model"
    provider = ResilientProvider(primary, fallback=fallback, max_retries=1, sleep=no_sleep)

    turn = provider.chat(MESSAGES, [])

    assert turn.text == "from fallback"
    assert provider.served_by == ("backup", "backup-model")
    assert provider.attempts == 2 + 1  # primary twice, fallback once


def test_error_is_raised_when_primary_and_fallback_both_fail():
    primary = ScriptedProvider([AIProviderError("a")])
    fallback = ScriptedProvider([AIProviderError("b")])
    provider = ResilientProvider(primary, fallback=fallback, max_retries=0, sleep=no_sleep)

    with pytest.raises(AIProviderError):
        provider.chat(MESSAGES, [])


def test_retries_are_bounded():
    primary = ScriptedProvider([AIProviderError("always")])
    provider = ResilientProvider(primary, max_retries=2, sleep=no_sleep)

    with pytest.raises(AIProviderError):
        provider.chat(MESSAGES, [])
    assert len(primary.calls) == 3  # one try plus two retries, no more


def test_fallback_must_be_configured_with_a_key():
    settings = Settings(
        database_url="sqlite://",
        llm_provider="gemini",
        gemini_api_key="g-key",
        fallback_llm_provider="openai",
        openai_api_key="",
    )
    with pytest.raises(ProviderNotConfiguredError):
        wrap_with_resilience(ScriptedProvider(["x"]), settings)


def test_no_fallback_setting_means_no_fallback():
    settings = Settings(database_url="sqlite://", llm_provider="gemini", gemini_api_key="g-key")

    wrapped = wrap_with_resilience(ScriptedProvider(["x"]), settings)

    assert isinstance(wrapped, ResilientProvider)
    assert wrapped.fallback is None


def test_openai_token_usage_is_read_from_the_reply():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [{"message": {"content": "hello"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 3},
            },
        )

    client = httpx.Client(transport=httpx.MockTransport(handler))
    turn = OpenAIProvider("sk-test", "gpt-test", http_client=client).chat(MESSAGES, [])

    assert turn.input_tokens == 12
    assert turn.output_tokens == 3


# ---- Cache ----

def test_memory_cache_entries_expire_after_their_ttl():
    clock = Clock(0.0)
    cache = MemoryCache(clock=clock)
    cache.set("k", {"v": 1}, ttl_seconds=10)

    clock.now = 9.9
    assert cache.get("k") == {"v": 1}

    clock.now = 10.0
    assert cache.get("k") is None


def test_entries_without_ttl_do_not_expire():
    clock = Clock(0.0)
    cache = MemoryCache(clock=clock)
    cache.set("k", "forever", ttl_seconds=None)

    clock.now = 10_000.0
    assert cache.get("k") == "forever"


def test_index_version_changes_on_every_bump():
    cache = MemoryCache()
    before = get_index_version(cache)

    bump_index_version(cache)

    assert get_index_version(cache) != before


# ---- Rate limiting ----

def test_rate_limiter_blocks_after_the_limit_and_recovers_after_the_window():
    clock = Clock(0.0)
    limiter = SlidingWindowRateLimiter(limit=2, window_seconds=60, clock=clock)

    limiter.check("client-a")
    limiter.check("client-a")
    with pytest.raises(RateLimitExceededError) as blocked:
        limiter.check("client-a")
    assert blocked.value.retry_after_seconds >= 1

    limiter.check("client-b")  # other clients are not affected

    clock.now = 61.0
    limiter.check("client-a")  # the window has passed


# ---- Tracing and cost ----

def test_cost_is_estimated_only_for_models_with_prices():
    pricing = parse_pricing('{"m": {"input_per_million": 2.0, "output_per_million": 4.0}}')

    assert estimate_cost(pricing, "m", 500_000, 250_000) == pytest.approx(2.0)
    assert estimate_cost(pricing, "unknown", 10, 10) is None
    assert estimate_cost(pricing, "m", None, 10) is None


def test_invalid_pricing_json_turns_cost_tracking_off_instead_of_failing():
    assert parse_pricing("{not json") == {}
    assert parse_pricing("") == {}


def test_failed_step_is_recorded_and_re_raised():
    trace = Trace(operation="test")

    with pytest.raises(ValueError):
        with trace.span("generation"):
            raise ValueError("bad")

    assert trace.spans[0]["name"] == "generation"
    assert trace.spans[0]["error"] == "ValueError"
    assert trace.spans[0]["latency_ms"] >= 0


def test_errors_that_cannot_be_fixed_by_retrying_go_straight_to_the_fallback():
    primary = ScriptedProvider([AIProviderError("wrong key", retryable=False)])
    fallback = ScriptedProvider(["from fallback"])
    provider = ResilientProvider(primary, fallback=fallback, max_retries=3, sleep=no_sleep)

    assert provider.chat([ChatMessage(role="user", content="hi")], []).text == "from fallback"
    assert len(primary.calls) == 1
