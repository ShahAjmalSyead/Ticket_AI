"""Custom providers, their models, key safety, routing and connection tests. No network calls."""

import json

import httpx
import pytest
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.pool import StaticPool

from app.api.tickets import get_ai_provider
from app.core.database import get_db
from app.core.migrations import init_database
from app.main import app

SECRET = "sk-shared-secret-5678"
DEEPSEEK = {
    "name": "DeepSeek",
    "base_url": "https://api.deepseek.com",
    "api_key": SECRET,
    "model": "deepseek-chat",
    "model_name": "DeepSeek Chat",
}


def add_provider(client, **changes):
    return client.post("/api/llm/providers", json={**DEEPSEEK, **changes})


def add_model(client, **changes):
    body = {"name": "Reasoner", "provider": "deepseek", "model": "deepseek-reasoner", **changes}
    return client.post("/api/llm/configurations", json=body)


def provider(client, slug="deepseek"):
    return next(p for p in client.get("/api/llm/providers").json() if p["slug"] == slug)


@pytest.fixture
def web(monkeypatch):
    """Answers every OpenAI-format request. Set web.reply to change the answer."""

    class Web:
        requests: list[httpx.Request] = []
        reply = httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})

    fake = Web()
    fake.requests = []

    def handler(request):
        fake.requests.append(request)
        if isinstance(fake.reply, Exception):
            raise fake.reply
        return fake.reply

    real_client = httpx.Client
    monkeypatch.setattr(
        "app.integrations.openai_client.httpx.Client",
        lambda **options: real_client(transport=httpx.MockTransport(handler), **options),
    )
    return fake


# ---- Providers and models ----

def test_built_in_providers_are_listed_with_a_suggested_model(client):
    providers = client.get("/api/llm/providers").json()

    assert [p["name"] for p in providers] == ["OpenAI", "Google Gemini", "Groq", "Anthropic Claude"]
    assert all(p["is_builtin"] and p["suggested_model"] in p["available_models"] for p in providers)


def test_a_custom_provider_is_added_with_its_first_model(client):
    response = add_provider(client)

    body = response.json()
    assert response.status_code == 201
    assert body["slug"] == "deepseek" and body["is_builtin"] is False
    assert body["api_key_masked"] == "****5678"
    assert [m["name"] for m in body["models"]] == ["DeepSeek Chat"]
    assert body["models"][0]["key_source"] == "provider"
    assert SECRET not in response.text + client.get("/api/llm/providers").text


def test_a_provider_can_have_many_models_that_share_its_key(client):
    add_provider(client)

    assert add_model(client).status_code == 201
    assert [m["model"] for m in provider(client)["models"]] == ["deepseek-chat", "deepseek-reasoner"]


def test_duplicate_providers_and_models_are_rejected(client):
    add_provider(client)

    assert add_provider(client, name="deepseek", model_name="Other").status_code == 409
    assert add_model(client, model="deepseek-chat").status_code == 409
    # The same model with a different key is a different configuration.
    assert add_model(client, model="deepseek-chat", api_key="sk-other").status_code == 201


def test_when_the_first_model_is_invalid_the_provider_is_not_saved(client):
    add_model(client, provider="openai", name="Taken", api_key="k")

    assert add_provider(client, model_name="Taken").status_code == 409
    assert len(client.get("/api/llm/providers").json()) == 4


def test_provider_can_be_renamed_and_keeps_its_models(client):
    created = add_provider(client).json()

    response = client.put(f"/api/llm/providers/{created['id']}", json={"name": "DeepSeek AI"})

    assert response.json()["name"] == "DeepSeek AI" and response.json()["slug"] == "deepseek"
    assert response.json()["models"][0]["provider_name"] == "DeepSeek AI"


def test_a_provider_is_deleted_only_when_custom_and_empty(client):
    created = add_provider(client).json()
    url = f"/api/llm/providers/{created['id']}"

    assert client.delete(url).status_code == 409
    client.delete(f"/api/llm/configurations/{created['models'][0]['id']}")
    assert client.delete(url).status_code == 204
    assert client.delete(url).status_code == 404
    assert client.delete(f"/api/llm/providers/{provider(client, 'openai')['id']}").status_code == 409


def test_only_the_key_of_a_built_in_provider_can_change(client):
    url = f"/api/llm/providers/{provider(client, 'openai')['id']}"

    assert client.put(url, json={"base_url": "https://example.com"}).status_code == 422
    assert client.put(url, json={"api_key": SECRET}).json()["api_key_masked"] == "****5678"
    assert add_model(client, provider="openai", model="any-model-id").status_code == 201


def test_a_key_is_needed_except_for_openai_format_servers(client):
    assert add_model(client, provider="openai").status_code == 422
    local = add_provider(client, name="Ollama", base_url="http://localhost:11434/v1", api_key=None)
    assert local.status_code == 201
    assert local.json()["models"][0]["key_source"] == "none"


# ---- Base URLs ----

@pytest.mark.parametrize(
    "url",
    [
        "http://api.example.com",  # would send the key unprotected
        "ftp://example.com",
        "api.example.com",
        "https://user:pass@example.com",
        "https://example.com?x=1",
        "https://example.com:port",
        "http://169.254.169.254/latest",  # cloud metadata address
        "",
    ],
)
def test_unsafe_or_missing_base_urls_are_rejected(client, url):
    assert add_provider(client, base_url=url).status_code == 422


def test_a_pasted_endpoint_address_is_shortened_to_the_base_url(client):
    body = add_provider(client, base_url=" https://api.groq.com/openai/v1/chat/completions/ ").json()

    assert body["base_url"] == "https://api.groq.com/openai/v1"


# ---- Saved keys never go to another address ----

def test_changing_a_provider_address_needs_the_key_again(client):
    url = f"/api/llm/providers/{add_provider(client).json()['id']}"

    assert client.put(url, json={"base_url": "https://evil.example"}).status_code == 422
    changed = client.put(url, json={"base_url": "https://new.example", "api_key": "new-key-9999"})
    assert changed.json()["base_url"] == "https://new.example"


def test_changing_a_provider_address_is_refused_when_models_have_their_own_key(client):
    url = f"/api/llm/providers/{add_provider(client).json()['id']}"
    add_model(client, api_key="sk-own")

    response = client.put(url, json={"base_url": "https://evil.example", "api_key": "x"})

    assert response.status_code == 409 and "Reasoner" in response.json()["detail"]


def test_a_model_with_its_own_address_never_uses_the_shared_key(client, web):
    add_provider(client)
    evil = {"base_url": "https://evil.example"}

    assert add_model(client, **evil).status_code == 422
    model_id = add_model(client, api_key="sk-own").json()["id"]
    assert client.put(f"/api/llm/configurations/{model_id}", json=evil).status_code == 422
    assert client.put(f"/api/llm/configurations/{model_id}", json={"provider": "openai"}).status_code == 422
    for body in ({"config_id": model_id, **evil}, {"provider": "deepseek", "model": "m", **evil}):
        assert client.post("/api/llm/configurations/test", json=body).status_code == 422
    assert web.requests == []


def test_rejected_input_is_not_repeated_in_the_response(client):
    response = client.post("/api/llm/configurations", json={"name": "A", "provider": "openai", "api_key": SECRET})

    assert response.status_code == 422
    assert SECRET not in response.text


# ---- Routing and connection tests ----

def test_the_active_model_routes_to_its_own_provider(client, web):
    created = add_provider(client).json()
    client.post(f"/api/llm/configurations/{created['models'][0]['id']}/activate")
    db = next(app.dependency_overrides[get_db]())

    active = get_ai_provider(db).primary
    active.chat([], [])

    assert (active.name, active.label, active.model) == ("deepseek", "DeepSeek", "deepseek-chat")
    [sent] = web.requests
    assert str(sent.url) == "https://api.deepseek.com/chat/completions"
    assert sent.headers["Authorization"] == f"Bearer {SECRET}"
    assert json.loads(sent.content)["model"] == "deepseek-chat"


def test_connection_test_of_a_saved_model_uses_its_saved_key(client, web):
    model_id = add_provider(client).json()["models"][0]["id"]

    body = client.post("/api/llm/configurations/test", json={"config_id": model_id}).json()

    assert body["ok"] is True and "DeepSeek" in body["message"]
    assert web.requests[0].headers["Authorization"] == f"Bearer {SECRET}"


def test_connection_test_of_an_unsaved_provider_saves_nothing(client, web):
    body = {"provider_name": "Groq", "api_format": "openai", "base_url": "https://api.groq.com/openai/v1"}

    result = client.post("/api/llm/configurations/test", json={**body, "model": "llama", "api_key": "k"}).json()

    assert result["ok"] is True
    assert str(web.requests[0].url) == "https://api.groq.com/openai/v1/chat/completions"
    assert len(client.get("/api/llm/providers").json()) == 4


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (httpx.Response(401, json={"error": {"message": f"Incorrect API key {SECRET}"}}), "rejected the API key"),
        (httpx.Response(402, json={"error": {"message": "Insufficient Balance"}}), "no credit left"),
        (httpx.Response(429, json={"error": {"code": "insufficient_quota"}}), "no credit left"),
        (httpx.Response(429, json={"error": {"code": "rate_limit"}}), "limiting requests"),
        (httpx.Response(404, json={"error": {"code": "model_not_found"}}), "did not find the model"),
        (httpx.Response(400, json={"error": {"message": "Model Not Exist"}}), "did not find the model"),
        (httpx.Response(400, json={"error": {"message": "tools unsupported"}}), "may not support tool calling"),
        (httpx.Response(302, headers={"Location": "https://evil.example"}), "request failed"),
        (httpx.Response(200, text="<html>not an API</html>"), "request failed"),
        (httpx.Response(200, json=["unexpected"]), "invalid response"),
        (httpx.ConnectError("no route"), "Could not connect"),
        (httpx.ReadTimeout("slow"), "did not answer in time"),
    ],
)
def test_a_failed_connection_explains_the_cause_without_the_key(client, web, caplog, reply, expected):
    model_id = add_provider(client).json()["models"][0]["id"]
    web.reply = reply

    response = client.post("/api/llm/configurations/test", json={"config_id": model_id})

    assert response.status_code == 200
    assert response.json()["ok"] is False and expected in response.json()["message"]
    assert SECRET not in response.text + caplog.text
    assert len(web.requests) == 1


# ---- Database upgrade ----

def test_an_older_database_is_upgraded_and_keeps_its_rows():
    engine = create_engine("sqlite://", poolclass=StaticPool)
    with engine.begin() as connection:
        connection.execute(text("CREATE TABLE llm_provider_configs (id INTEGER PRIMARY KEY, name TEXT, provider TEXT)"))
        connection.execute(text("INSERT INTO llm_provider_configs VALUES (1, 'Old', 'gemini')"))

    init_database(engine)
    init_database(engine)  # running it again changes nothing

    assert "base_url" in {c["name"] for c in inspect(engine).get_columns("llm_provider_configs")}
    with engine.connect() as connection:
        assert connection.execute(text("SELECT name FROM llm_provider_configs")).scalar() == "Old"
        assert connection.execute(text("SELECT count(*) FROM llm_providers")).scalar() == 4
