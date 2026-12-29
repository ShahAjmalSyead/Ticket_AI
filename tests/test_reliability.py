"""Shared cache and rate limits (Redis), saved fallback, time budget, guardrails, streaming and escalation."""

import json

import fakeredis
import pytest

from app.api.dependencies import get_rate_limiter
from app.api.tickets import get_ai_provider
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import AIProviderError, RateLimitExceededError
from app.integrations.resilience import ResilientProvider
from app.main import app
from app.repositories.knowledge_repository import KnowledgeRepository
from app.services.cache import KEY_PREFIX, REDIS_PAUSE_SECONDS, MemoryCache, RedisCache, RedisConnection
from app.services.rate_limit import RedisRateLimiter, SlidingWindowRateLimiter
from app.services.retrieval import HybridRetriever
from app.services.text_metrics import source_marks, support_problems
from evaluation.offline import HashingEmbedder
from tests.helpers import ScriptedProvider, draft_json
from tests.test_grounded_assist import NO_ANSWER, PAYMENT_TICKET, ask, make_assist
from tests.test_phase2_api import create_ticket, load_sample, use_provider
from tests.test_resilience_cache_and_limits import Clock

QUERY = "my card payment was declined"


class BrokenRedis:
    """Every command fails, as when the server is down."""

    def __init__(self):
        self.calls = 0

    def __getattr__(self, name):
        def fail(*args, **kwargs):
            self.calls += 1
            raise ConnectionError("redis://user:secret-password@host is down")

        return fail


@pytest.fixture
def redis_server():
    return fakeredis.FakeRedis()


def retriever(seeded, cache) -> HybridRetriever:
    return HybridRetriever(KnowledgeRepository(seeded.db), seeded.vectors, HashingEmbedder(), cache, cache_ttl_seconds=300)


# ---- Redis cache ----

def test_search_results_are_shared_through_redis_and_expire(seeded, redis_server):
    first = retriever(seeded, RedisCache(RedisConnection("", redis_server))).search(QUERY)
    second = retriever(seeded, RedisCache(RedisConnection("", redis_server))).search(QUERY)  # another process

    assert (first.cache_hit, second.cache_hit) == (False, True)
    assert second.candidates == first.candidates
    [key] = redis_server.keys()
    assert key.decode().startswith(KEY_PREFIX)
    assert 0 < redis_server.ttl(key) <= 300


def test_the_customers_question_is_not_stored_in_redis(seeded, redis_server):
    retriever(seeded, RedisCache(RedisConnection("", redis_server))).search("zebra4111 card payment declined")

    [key] = redis_server.keys()
    assert "zebra4111" not in key.decode() + redis_server.get(key).decode()


def test_a_redis_outage_does_not_break_or_slow_down_requests(seeded, caplog):
    server, clock = BrokenRedis(), Clock()
    cache = RedisCache(RedisConnection("", server, clock))

    for _ in range(5):
        assert retriever(seeded, cache).search(QUERY).candidates
    assert server.calls == 1  # after the first failure Redis is left alone for a while

    clock.now = REDIS_PAUSE_SECONDS + 1
    retriever(seeded, cache).search(QUERY)
    assert server.calls == 2
    assert "secret-password" not in caplog.text


def test_an_unreadable_entry_is_a_miss(redis_server):
    redis_server.set(KEY_PREFIX + "k", "not json")

    assert RedisCache(RedisConnection("", redis_server)).get("k") is None


def test_changes_made_by_another_process_are_never_hidden_by_the_cache(seeded):
    """The seed script runs on its own, so it cannot tell the server's cache about its changes."""
    cache = MemoryCache()
    before = retriever(seeded, cache).search(QUERY)
    assert retriever(seeded, cache).search(QUERY).cache_hit is True

    seeded.service.delete(before.candidates[0].document_id)
    after = retriever(seeded, cache).search(QUERY)

    assert after.cache_hit is False
    assert before.candidates[0].document_id not in {c.document_id for c in after.candidates}


def test_the_memory_cache_drops_its_oldest_entry_when_full():
    cache = MemoryCache(max_items=2)
    for key in "abc":
        cache.set(key, key, None)

    assert [cache.get(key) for key in "abc"] == [None, "b", "c"]


# ---- Rate limiting ----

def test_the_rate_limit_is_shared_between_processes(redis_server):
    clock = Clock(1000.0)
    one, two = (RedisRateLimiter(RedisConnection("", redis_server), 2, 60, clock) for _ in range(2))

    one.check("1.2.3.4")
    clock.now += 10
    two.check("1.2.3.4")
    with pytest.raises(RateLimitExceededError) as blocked:
        one.check("1.2.3.4")
    assert 50 <= blocked.value.retry_after_seconds <= 51  # when the first call leaves the window

    one.check("5.6.7.8")  # another client
    assert b"1.2.3.4" not in b"".join(redis_server.keys())
    clock.now += 51
    one.check("1.2.3.4")  # the refused call did not count


def test_calls_are_still_limited_while_redis_is_down():
    limiter = RedisRateLimiter(RedisConnection("", BrokenRedis()), limit=1)

    limiter.check("a")
    with pytest.raises(RateLimitExceededError):
        limiter.check("a")


def test_ticket_analysis_is_rate_limited(client):
    ticket_id = create_ticket(client)
    limiter = SlidingWindowRateLimiter(limit=1)
    app.dependency_overrides[get_rate_limiter] = lambda: limiter

    assert client.post(f"/api/tickets/{ticket_id}/analyze").status_code == 200
    blocked = client.post(f"/api/tickets/{ticket_id}/analyze")
    assert blocked.status_code == 429 and blocked.headers["retry-after"]


# ---- Time budget and fallback ----

def test_no_retry_starts_after_the_time_budget_but_the_fallback_is_tried():
    clock = Clock()

    class Slow(ScriptedProvider):
        def chat(self, messages, tools):
            clock.now += 30
            return super().chat(messages, tools)

    primary, fallback = Slow([AIProviderError("no answer in time")]), Slow(["ok"])
    provider = ResilientProvider(
        primary, fallback, max_retries=5, sleep=lambda _: None, retry_budget_seconds=45, clock=clock
    )

    assert provider.chat([], []).text == "ok"
    assert (len(primary.calls), len(fallback.calls)) == (2, 1)
    provider.chat([], [])  # the budget is per request, not for the provider's lifetime
    assert len(primary.calls) == 4


def save_model(client, name, model) -> int:
    body = {"name": name, "provider": "openai", "model": model, "api_key": "sk-test"}
    return client.post("/api/llm/configurations", json=body).json()["id"]


def current_provider(client):
    return get_ai_provider(next(app.dependency_overrides[get_db]()))


def test_a_saved_model_can_be_the_fallback(client):
    main, spare = save_model(client, "Main", "m1"), save_model(client, "Spare", "m2")
    client.post(f"/api/llm/configurations/{main}/activate")

    assert client.post(f"/api/llm/configurations/{main}/fallback").status_code == 409
    assert client.post(f"/api/llm/configurations/{spare}/fallback").json()["is_fallback"] is True
    provider = current_provider(client)
    assert (provider.primary.model, provider.fallback.model) == ("m1", "m2")
    assert provider.retry_budget_seconds == settings.llm_retry_budget_seconds

    assert client.delete("/api/llm/fallback").status_code == 204
    assert current_provider(client).fallback is None


def test_a_model_stops_being_the_fallback_when_it_is_put_in_use(client):
    main, spare = save_model(client, "Main", "m1"), save_model(client, "Spare", "m2")
    client.post(f"/api/llm/configurations/{main}/activate")
    client.post(f"/api/llm/configurations/{spare}/fallback")

    assert client.post(f"/api/llm/configurations/{spare}/activate").json()["is_fallback"] is False
    assert current_provider(client).fallback is None


# ---- Guardrails: unsupported replies are not shown as verified ----

SOURCE = ["Refunds are paid within 14 days. Update the app to version 4.2.1, then sign in again."]


@pytest.mark.parametrize(
    "reply",
    [
        "Refunds are paid within 14 days [S1].",
        "1. Update the app to version 4.2.1 [S1].\n2. Sign in again.",
        "Please try: 1) Update the app to version 4.2.1. 2) Sign in again [S1, S2].",
        "Your refund for order 981 is paid within 14 days.",  # the number is from the ticket
    ],
)
def test_supported_replies_have_no_problem(reply):
    assert support_problems(reply, SOURCE, "Where is the refund for order 981?") == []


@pytest.mark.parametrize("reply", ["Refunds are paid within 30 days.", "Refunds are paid within 30. Then sign in."])
def test_an_invented_figure_is_named(reply):
    [problem] = support_problems(reply, SOURCE, "refund")
    assert "30" in problem


def test_only_bracketed_marks_are_sources():
    assert source_marks("Try your Galaxy S9 [S1], then [S2, S3].") == {1, 2, 3}


@pytest.mark.parametrize(
    ("reply", "reason"),
    [
        ("Check your card details and contact your bank. You get a refund of 500 dollars [S1].", "500"),
        ("Phone our courier hotline, a driver shares live GPS and brings free vouchers [S1].", "not found in the sources"),
        ("Please check your card details and contact your bank [S1] [S9].", "were not retrieved"),
    ],
)
def test_a_reply_that_goes_beyond_its_sources_needs_review(seeded, reply, reason):
    provider = ScriptedProvider([draft_json(suggested_response=reply, cited_sources=[1])])

    response = ask(make_assist(seeded, provider), PAYMENT_TICKET)

    assert response.status == "needs_review" and response.escalation_recommended is True
    assert response.suggested_response is None and response.unverified_draft == reply
    assert any(reason in r for r in response.review_reasons)


# ---- Streaming ----

def events(response) -> list[tuple[str, dict]]:
    blocks = [block.split("\n") for block in response.text.strip().split("\n\n")]
    return [(event.removeprefix("event: "), json.loads(data.removeprefix("data: "))) for event, data in blocks]


def test_the_stream_reports_a_retry_and_streams_no_unverified_text(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    use_provider(ScriptedProvider(["not json", draft_json(confidence="low")]))

    sent = events(client.post(f"/api/tickets/{create_ticket(client)}/assist/stream"))

    assert [d["step"] for e, d in sent if e == "progress"] == ["searching", "drafting", "redrafting"]
    assert not [d for e, d in sent if e == "token"]
    assert sent[-1][0] == "done" and sent[-1][1]["reply_id"]


def test_a_failure_during_the_stream_is_reported_as_an_event(client, caplog):
    use_provider(ScriptedProvider([RuntimeError("private detail")]))

    response = client.post(f"/api/tickets/{create_ticket(client)}/assist/stream")

    assert events(response)[-1][0] == "error"
    assert "private detail" not in response.text + caplog.text


# ---- Human escalation ----

def test_an_unsupported_case_is_escalated_with_its_reason(client):
    ticket_id = create_ticket(client, description=NO_ANSWER[1])
    use_provider(ScriptedProvider([draft_json(evidence_sufficient=False)]))

    client.post(f"/api/tickets/{ticket_id}/assist")

    [ticket] = client.get("/api/tickets?escalated=true").json()
    assert ticket["id"] == ticket_id and ticket["escalated_at"]
    assert "knowledge base" in ticket["escalation_reason"]


def test_a_verified_reply_is_not_escalated(client):
    load_sample(client, "troubleshooting_payments.md", "Troubleshooting", "Billing")
    use_provider(ScriptedProvider([draft_json()]))

    client.post(f"/api/tickets/{create_ticket(client)}/assist")

    assert client.get("/api/tickets?escalated=true").json() == []


def test_a_critical_ticket_is_escalated_even_if_the_ai_does_not_ask(client, fake_ai):
    fake_ai.result.priority, fake_ai.result.requires_escalation = "Critical", False

    ticket = client.post(f"/api/tickets/{create_ticket(client)}/analyze").json()

    assert ticket["requires_escalation"] is True
    assert "Critical" in ticket["escalation_reason"]


def test_an_agent_can_escalate_and_resolve(client):
    url = f"/api/tickets/{create_ticket(client)}/escalation"

    assert client.post(url, json={"reason": ""}).status_code == 422
    assert client.post(url, json={"reason": "Angry customer"}).json()["escalation_reason"] == "Angry customer"
    assert client.post(url, json={"reason": "Second"}).json()["escalation_reason"] == "Angry customer"
    assert client.delete(url).json()["escalated_at"] is None
    assert client.get("/api/tickets?escalated=true").json() == []
    assert client.post("/api/tickets/999/escalation", json={"reason": "x"}).status_code == 404
    assert client.delete("/api/tickets/999/escalation").status_code == 404
