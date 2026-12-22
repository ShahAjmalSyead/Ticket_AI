"""Prices and costs per model: OpenAI, Gemini and Groq, switching, history, and missing prices. No network calls."""

import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from app.api.tickets import get_ai_provider
from app.core.config import settings
from app.core.exceptions import AIProviderError
from app.core.migrations import init_database
from app.main import app
from app.models.trace import LLMTrace
from app.services.metrics_service import summarize_traces
from app.services.pricing import calculate_cost
from app.services.tracing import Trace
from tests.helpers import ScriptedProvider, draft_json
from tests.test_phase2_api import create_ticket, use_provider
from tests.test_tracing import backup, latest, resilient

ANALYSIS = json.dumps(
    {
        "category": "Billing", "priority": "High", "sentiment": "Negative", "summary": "Charged twice.",
        "requires_escalation": False, "suggested_response": "We are checking the charge.",
    }
)
OPENAI, GEMINI, GROQ = ("openai", "gpt-6.2-sol"), ("gemini", "gemini-3.5-flash-lite"), ("groq", "openai/gpt-oss-120b")


@pytest.fixture
def ai(client, monkeypatch):
    """The real provider clients and model selection, with only the network replaced.

    ai.tokens is what the provider reports: (input, output), or None to report nothing.
    """
    app.dependency_overrides.pop(get_ai_provider)
    monkeypatch.setattr(settings, "llm_max_retries", 0)
    fake = SimpleNamespace(tokens=None, asked=[])

    def openai_reply(request):
        fake.asked.append(json.loads(request.content)["model"])
        usage = fake.tokens and {"prompt_tokens": fake.tokens[0], "completion_tokens": fake.tokens[1]}
        return httpx.Response(200, json={"choices": [{"message": {"content": ANALYSIS}}], "usage": usage})

    def gemini_reply(model, **_):
        fake.asked.append(model)
        usage = fake.tokens and SimpleNamespace(
            prompt_token_count=fake.tokens[0], candidates_token_count=fake.tokens[1], thoughts_token_count=None
        )
        parts = SimpleNamespace(parts=[SimpleNamespace(text=ANALYSIS, function_call=None)])
        return SimpleNamespace(candidates=[SimpleNamespace(content=parts)], usage_metadata=usage)

    monkeypatch.setattr(
        "app.integrations.openai_client.OpenAIProvider._send",
        lambda self, payload: _answered(openai_reply, self.url, payload),
    )
    monkeypatch.setattr(
        "app.integrations.gemini_client.genai.Client",
        lambda **_: SimpleNamespace(models=SimpleNamespace(generate_content=gemini_reply)),
    )
    return fake


def _answered(reply, url, payload):
    request = httpx.Request("POST", url, json=payload)
    response = reply(request)
    response.request = request
    return response


def add_model(client, provider, model) -> int:
    body = {"name": f"{provider} {model}", "provider": provider, "model": model, "api_key": "test-key-1234"}
    return client.post("/api/llm/configurations", json=body).json()["id"]


def select(client, config_id) -> None:
    assert client.post(f"/api/llm/configurations/{config_id}/activate").status_code == 200


def analyze(client, ai, tokens) -> dict:
    ai.tokens = tokens
    assert client.post(f"/api/tickets/{create_ticket(client)}/analyze").status_code == 200
    return latest(client)


def set_price(client, provider, model, sent, received):
    body = {"provider": provider, "model": model, "input_per_million": sent, "output_per_million": received}
    return client.put("/api/llm/pricing", json=body)


def costs(item) -> tuple:
    return item["input_cost"], item["output_cost"], item["estimated_cost"]


# ---- Each provider at its own price ----

@pytest.mark.parametrize(
    ("chosen", "prices", "tokens", "expected"),
    [
        (OPENAI, (2.0, 10.0), (1_500, 400), (0.003, 0.004, 0.007)),
        (OPENAI, (2.0, 10.0), (1_000_000, 1_000_000), (2.0, 10.0, 12.0)),
        (GEMINI, (0.3, 2.5), (2_000, 600), (0.0006, 0.0015, 0.0021)),
        (GROQ, (0.33, 0.71), (10_000, 1_000), (0.0033, 0.00071, 0.00401)),
        (GROQ, (0.33, 0.71), (1, 0), (0.00000033, 0.0, 0.00000033)),
    ],
)
def test_a_request_is_priced_for_the_selected_provider_and_model(client, ai, chosen, prices, tokens, expected):
    set_price(client, *chosen, *prices)
    select(client, add_model(client, *chosen))

    trace = analyze(client, ai, tokens)

    assert (trace["provider"], trace["model"]) == chosen
    assert (trace["input_tokens"], trace["output_tokens"]) == tokens
    assert costs(trace) == pytest.approx(expected, abs=1e-12)
    assert trace["usage_estimated"] is False and trace["created_at"]
    [call] = trace["spans"]
    assert (call["input_per_million"], call["output_per_million"], call["usage"]) == (*prices, "reported")


def test_switching_models_switches_the_price(client, ai):
    models = {OPENAI: (2.0, 10.0), GEMINI: (0.3, 2.5), GROQ: (0.33, 0.71)}
    ids = {}
    for chosen, prices in models.items():
        set_price(client, *chosen, *prices)
        ids[chosen] = add_model(client, *chosen)

    for chosen in [OPENAI, GROQ, GEMINI, OPENAI]:
        select(client, ids[chosen])
        trace = analyze(client, ai, (1_000_000, 100_000))
        sent, received = models[chosen]
        assert costs(trace) == pytest.approx((sent, received / 10, sent + received / 10))
    assert ai.asked == [OPENAI[1], GROQ[1], GEMINI[1], OPENAI[1]]

    metrics = client.get("/api/llm/metrics").json()
    assert metrics["by_provider"]["openai"]["requests"] == 2
    assert metrics["by_model"]["groq/openai/gpt-oss-120b"]["model"] == GROQ[1]
    assert metrics["input_cost"] == pytest.approx(2 + 0.33 + 0.3 + 2)
    assert metrics["output_cost"] == pytest.approx(1 + 0.071 + 0.25 + 1)
    assert metrics["estimated_cost"] == pytest.approx(metrics["input_cost"] + metrics["output_cost"])
    for group in ("by_provider", "by_model"):
        for name in ("input_tokens", "output_tokens", "input_cost", "output_cost", "estimated_cost"):
            assert sum(entry[name] for entry in metrics[group].values()) == pytest.approx(metrics[name])


def test_the_same_model_name_has_its_own_price_at_each_provider(client, ai):
    set_price(client, "openai", "shared-model", 1, 1)
    set_price(client, "groq", "shared-model", 5, 5)

    for provider, expected in (("openai", 1), ("groq", 5)):
        select(client, add_model(client, provider, "shared-model"))
        assert analyze(client, ai, (1_000_000, 0))["estimated_cost"] == pytest.approx(expected)


# ---- Missing prices ----

def test_a_model_without_a_price_has_no_cost_until_one_is_set(client, ai):
    select(client, add_model(client, "groq", "brand-new-model"))

    trace = analyze(client, ai, (700, 70))
    assert (trace["input_tokens"], trace["output_tokens"]) == (700, 70)
    assert costs(trace) == (None, None, None)
    metrics = client.get("/api/llm/metrics").json()
    assert costs(metrics) == (None, None, None) and metrics["calls_without_price"] == 1

    set_price(client, "groq", "brand-new-model", 1, 1)
    assert analyze(client, ai, (1_000_000, 0))["estimated_cost"] == pytest.approx(1)
    assert client.get(f"/api/llm/traces/{trace['id']}").json()["estimated_cost"] is None
    metrics = client.get("/api/llm/metrics").json()
    assert metrics["estimated_cost"] == pytest.approx(1) and metrics["calls_without_price"] == 1


@pytest.mark.parametrize("price", [{}, None, {"input_per_million": 1}, {"input_per_million": -1, "output_per_million": 1},
                                   {"input_per_million": "x", "output_per_million": 1},
                                   {"input_per_million": float("nan"), "output_per_million": 1}])
def test_an_unusable_price_is_treated_as_missing(price):
    assert calculate_cost({"m": price}, "p", "m", 10, 10) is None


def test_a_free_model_costs_zero_and_is_not_missing():
    assert calculate_cost({("p", "m"): {"input_per_million": 0, "output_per_million": 0}}, "p", "m", 10, 10).total == 0


def test_the_env_price_only_fills_gaps(client, ai, monkeypatch):
    in_env = {GROQ[1]: {"input_per_million": 9, "output_per_million": 9}, "env-only": {"input_per_million": 3, "output_per_million": 3}}
    monkeypatch.setattr(settings, "llm_pricing_json", json.dumps(in_env))
    set_price(client, *GROQ, 1, 1)

    for model, expected in ((GROQ[1], 1), ("env-only", 3)):
        select(client, add_model(client, "groq", model))
        assert analyze(client, ai, (1_000_000, 0))["estimated_cost"] == pytest.approx(expected)
    listed = client.get("/api/llm/pricing").json()
    assert [p["input_per_million"] for p in listed if p["provider"] is None] == [9, 3]


# ---- History ----

def test_changing_or_removing_a_price_never_changes_recorded_costs(client, ai):
    set_price(client, *GEMINI, 1, 2)
    select(client, add_model(client, *GEMINI))
    old = analyze(client, ai, (1_000_000, 1_000_000))

    changed = set_price(client, *GEMINI, 10, 20).json()
    new = analyze(client, ai, (1_000_000, 1_000_000))

    assert old["estimated_cost"] == pytest.approx(3) and new["estimated_cost"] == pytest.approx(30)
    assert client.delete(f"/api/llm/pricing/{changed['id']}").status_code == 204
    assert client.get(f"/api/llm/traces/{old['id']}").json() == old
    assert client.get("/api/llm/metrics").json()["estimated_cost"] == pytest.approx(33)


# ---- Tokens ----

def test_tokens_are_estimated_and_labelled_when_the_provider_reports_none(client, ai):
    set_price(client, *OPENAI, 1, 1)
    select(client, add_model(client, *OPENAI))

    trace = analyze(client, ai, None)

    assert trace["usage_estimated"] is True and trace["spans"][0]["usage"] == "estimated"
    assert trace["output_tokens"] == -(-len(ANALYSIS) // 4)
    assert trace["input_tokens"] > 100  # the prompt and the tools
    assert trace["estimated_cost"] == pytest.approx((trace["input_tokens"] + trace["output_tokens"]) / 1e6)
    assert client.get("/api/llm/metrics").json()["calls_with_estimated_tokens"] == 1


def test_a_reported_number_is_kept_when_only_the_other_is_missing():
    trace = Trace("test")
    trace.chat(ScriptedProvider(["12345678"], input_tokens=50, output_tokens=None), [], [])

    assert (trace.input_tokens, trace.output_tokens, trace.usage_estimated) == (50, 2, True)


def test_a_fallback_answer_is_counted_for_the_fallback_model():
    prices = {("scripted", "scripted-model"): {"input_per_million": 1, "output_per_million": 0},
              ("backup", "backup-model"): {"input_per_million": 5, "output_per_million": 0}}
    provider = resilient(ScriptedProvider(["ok", AIProviderError("down")]), backup(["ok"]), retries=0)
    trace = Trace("test", pricing=prices)
    trace.chat(provider, [], [])
    trace.chat(provider, [], [])

    metrics = summarize_traces([LLMTrace(**trace.to_record())])

    assert metrics["requests"] == 1 and metrics["input_tokens"] == 400
    first, second = metrics["by_model"]["scripted/scripted-model"], metrics["by_model"]["backup/backup-model"]
    assert (first["input_tokens"], first["estimated_cost"]) == (200, pytest.approx(0.0002))
    assert (second["input_tokens"], second["estimated_cost"]) == (200, pytest.approx(0.001))


def test_a_failed_request_has_no_tokens_and_no_cost(client):
    use_provider(ScriptedProvider([AIProviderError("down")]))
    client.post(f"/api/tickets/{create_ticket(client)}/analyze")

    metrics = client.get("/api/llm/metrics").json()

    assert (metrics["errors"], metrics["input_tokens"], metrics["calls_without_price"]) == (1, 0, 0)


def test_a_grounded_reply_is_recorded_with_its_cost(client):
    set_price(client, "openai", "x", 1, 1)
    provider = ScriptedProvider([draft_json()], input_tokens=1_000_000, output_tokens=0)
    provider.name, provider.model = "openai", "x"
    use_provider(provider)

    client.post(f"/api/tickets/{create_ticket(client)}/assist")

    assert latest(client, operation="assist")["input_cost"] == pytest.approx(1)


def test_a_connection_test_is_recorded_because_it_costs_tokens_too(client, ai):
    set_price(client, *GROQ, 1, 1)
    config_id = add_model(client, *GROQ)
    ai.tokens = (100, 5)

    assert client.post("/api/llm/configurations/test", json={"config_id": config_id}).json()["ok"] is True

    trace = latest(client, operation="connection_test")
    assert (trace["provider"], trace["input_tokens"], trace["ticket_id"]) == ("groq", 100, None)
    assert trace["estimated_cost"] == pytest.approx(0.000105)
    assert "test-key" not in json.dumps(trace)


# ---- Managing prices ----

def test_a_price_is_added_changed_listed_and_removed(client):
    added = set_price(client, "groq", " new/model ", 1, 2).json()
    changed = set_price(client, "groq", "new/model", 3, 4).json()

    assert changed["id"] == added["id"] and changed["currency"] == "USD"
    assert changed["updated_at"] > added["updated_at"]
    [listed] = [p for p in client.get("/api/llm/pricing").json() if p["model"] == "new/model"]
    assert listed == changed and listed["output_per_million"] == 4
    assert client.delete(f"/api/llm/pricing/{added['id']}").status_code == 204
    assert client.delete(f"/api/llm/pricing/{added['id']}").status_code == 404


@pytest.mark.parametrize(
    "changes",
    [{"provider": "nobody"}, {"model": " "}, {"input_per_million": -1}, {"output_per_million": None}, {"currency": "EUR"}],
)
def test_an_invalid_price_is_refused(client, changes):
    body = {"provider": "openai", "model": "m", "input_per_million": 1, "output_per_million": 1, **changes}
    assert client.put("/api/llm/pricing", json=body).status_code == 422


# ---- Prediction ----

def test_a_prediction_uses_the_selected_model_and_its_price(client):
    set_price(client, *OPENAI, 2, 10)
    set_price(client, *GROQ, 1, 1)

    def predict(**params):
        return client.get("/api/llm/pricing/predict", params={"input_tokens": 1000, "output_tokens": 500, **params})

    assert predict().json()["model"] == settings.gemini_model  # nothing selected: the .env settings
    select(client, add_model(client, *OPENAI))
    result = predict(requests=1000).json()
    assert (result["provider"], result["model"]) == OPENAI
    assert (result["input_cost"], result["output_cost"], result["total_cost"]) == pytest.approx((2, 5, 7))
    assert predict(provider="groq", model=GROQ[1]).json()["total_cost"] == pytest.approx(0.0015)
    assert predict(provider="groq", model="unknown").json()["total_cost"] is None
    assert predict(provider="groq").status_code == 422
    assert client.get("/api/llm/metrics").json()["requests"] == 0  # nothing was sent


# ---- Older databases ----

def test_an_older_database_gets_the_new_columns_and_keeps_its_costs():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as db:
        db.execute(text("CREATE TABLE llm_traces (id INTEGER PRIMARY KEY, input_tokens INTEGER, estimated_cost FLOAT)"))
        db.execute(text("INSERT INTO llm_traces VALUES (1, 500, 0.25)"))

    init_database(engine)
    with engine.begin() as db:
        db.execute(text("DELETE FROM model_prices WHERE provider = 'openai'"))
        db.execute(text("UPDATE model_prices SET input_per_million = 99 WHERE provider = 'gemini'"))
    init_database(engine)  # a restart does not bring starter prices back or overwrite changes

    assert {"input_cost", "output_cost", "usage_estimated"} <= {c["name"] for c in inspect(engine).get_columns("llm_traces")}
    with engine.connect() as db:
        assert db.execute(text("SELECT input_tokens, input_cost, estimated_cost FROM llm_traces")).one() == (500, None, 0.25)
        rows = db.execute(text("SELECT provider, input_per_million FROM model_prices")).all()
    assert {r.provider for r in rows} == {"gemini", "groq", "anthropic"}
    assert all(r.input_per_million == 99 for r in rows if r.provider == "gemini")


def test_a_trace_from_before_the_split_still_counts():
    old = LLMTrace(status="ok", provider="p", model="m", latency_ms=1, input_tokens=10, output_tokens=5, estimated_cost=0.5,
                   spans=[{"name": "generation", "input_tokens": 10, "output_tokens": 5, "estimated_cost": 0.5}])

    metrics = summarize_traces([old])

    assert (metrics["input_tokens"], metrics["output_tokens"]) == (10, 5)
    assert costs(metrics) == (None, None, 0.5) and metrics["calls_without_price"] == 0
