"""The model dropdown: starting lists, the provider's own list, Groq, and upgrading older databases."""

import json
from types import SimpleNamespace

import httpx
import pytest
from sqlalchemy import create_engine, text
from sqlalchemy.pool import StaticPool

from app.core.exceptions import AIProviderError
from app.core.migrations import init_database
from app.integrations.anthropic_client import AnthropicProvider
from app.integrations.base import ChatMessage, ToolSpec
from app.integrations.gemini_client import GeminiProvider
from app.integrations.model_catalog import STARTING_MODELS, chat_models
from app.integrations.openai_client import OpenAIProvider
from tests.test_llm_providers_api import provider, web  # noqa: F401  (web is a fixture)

KEY = "gsk-private-key-1234"
GROQ_MODELS = {
    "data": [
        {"id": "whisper-large-v3", "created": 9},
        {"id": "older-chat", "created": 1},
        {"id": "newer-chat", "created": 5},
        {"id": "openai/gpt-oss-safeguard-20b", "created": 7},
    ]
}


def models_of(client, slug, **body):
    return client.post(f"/api/llm/providers/{provider(client, slug)['id']}/models", json=body)


def test_every_provider_offers_models_before_a_key_is_entered(client, web):  # noqa: F811
    for slug, expected in STARTING_MODELS.items():
        body = models_of(client, slug).json()
        assert body["live"] is False and body["message"] is None
        assert body["models"][: len(expected)] == expected == chat_models(expected)
    assert web.requests == []  # nothing is sent without a key


def test_with_a_key_the_providers_own_chat_models_are_listed(client, web, caplog):  # noqa: F811
    web.reply = httpx.Response(200, json=GROQ_MODELS)

    response = models_of(client, "groq", api_key=KEY)

    assert response.json() == {"models": ["newer-chat", "older-chat"], "live": True, "message": None}
    assert str(web.requests[0].url) == "https://api.groq.com/openai/v1/models"
    assert web.requests[0].headers["Authorization"] == f"Bearer {KEY}"
    assert provider(client, "groq")["api_key_masked"] is None  # only used, not saved
    assert KEY not in response.text + caplog.text


@pytest.mark.parametrize(
    ("reply", "expected"),
    [
        (httpx.Response(401, json={"error": f"bad key {KEY}"}), "rejected the API key"),
        (httpx.Response(200, json={"unexpected": 1}), "request failed"),
        (httpx.Response(200, json={"data": []}), "no chat models"),
        (httpx.ConnectError("no route"), "Could not connect"),
    ],
)
def test_a_failed_lookup_keeps_the_starting_list_and_says_why(client, web, caplog, reply, expected):  # noqa: F811
    web.reply = reply

    response = models_of(client, "groq", api_key=KEY)

    assert response.status_code == 200
    assert response.json()["models"] == STARTING_MODELS["groq"]
    assert response.json()["live"] is False and expected in response.json()["message"]
    assert KEY not in response.text + caplog.text


def test_models_of_an_unknown_provider_return_404(client):
    assert client.post("/api/llm/providers/999/models", json={}).status_code == 404


def test_a_groq_model_is_saved_retrieved_and_selected(client, web):  # noqa: F811
    body = {"name": "Groq fast", "provider": "groq", "model": "openai/gpt-oss-20b", "api_key": KEY}
    saved = client.post("/api/llm/configurations", json=body).json()
    other = client.post(
        "/api/llm/configurations", json={"name": "C", "provider": "anthropic", "model": "claude-opus-5-5", "api_key": "k"}
    ).json()

    client.post(f"/api/llm/configurations/{other['id']}/activate")
    client.post(f"/api/llm/configurations/{saved['id']}/activate")

    listed = client.get("/api/llm/configurations")
    assert [(m["model"], m["is_active"]) for m in listed.json()] == [("openai/gpt-oss-20b", True), ("claude-opus-5-5", False)]
    assert KEY not in listed.text and listed.json()[0]["api_key_masked"] == "****1234"
    assert client.post("/api/llm/configurations/test", json={"config_id": saved["id"]}).json()["ok"] is True
    assert str(web.requests[0].url) == "https://api.groq.com/openai/v1/chat/completions"


# ---- Clients ----

def test_gemini_lists_only_models_that_generate_text():
    gemini = GeminiProvider(api_key="k", model="")
    listed = [
        SimpleNamespace(name="models/gemini-a", supported_actions=["generateContent"]),
        SimpleNamespace(name="models/embedding", supported_actions=["embedContent"]),
        SimpleNamespace(name="models/other", supported_actions=None),
    ]
    gemini.client = SimpleNamespace(models=SimpleNamespace(list=lambda: listed))

    assert gemini.list_models() == ["gemini-a"]


def test_claude_lists_its_models():
    page = SimpleNamespace(data=[SimpleNamespace(id="claude-a"), SimpleNamespace(id="claude-b")])
    fake = SimpleNamespace(models=SimpleNamespace(list=lambda limit: page))

    assert AnthropicProvider("k", "", client=fake).list_models() == ["claude-a", "claude-b"]


def test_openai_models_that_need_another_api_are_left_out():
    reply = {"data": [{"id": "gpt-5.5-pro"}, {"id": "o3-pro-2025-06-10"}, {"id": "gpt-6-luna"}]}
    http = httpx.Client(transport=httpx.MockTransport(lambda request: httpx.Response(200, json=reply)))

    assert OpenAIProvider("k", "", http_client=http).list_models() == ["gpt-6-luna"]


@pytest.mark.parametrize(("accepts_none", "calls"), [(True, 2), (False, 2)])
def test_functions_are_called_again_without_reasoning_when_the_model_requires_it(accepts_none, calls):
    sent = []

    def handler(request):
        sent.append(json.loads(request.content))
        if accepts_none and sent[-1].get("reasoning_effort") == "none":
            return httpx.Response(200, json={"choices": [{"message": {"content": "OK"}}]})
        return httpx.Response(400, json={"error": {"message": "Function tools need reasoning_effort 'none'"}})

    openai = OpenAIProvider("k", "gpt-6-luna", http_client=httpx.Client(transport=httpx.MockTransport(handler)))
    messages, tools = [ChatMessage(role="user", content="hi")], [ToolSpec("t", "d", {"type": "object"})]

    if accepts_none:
        assert openai.chat(messages, tools).text == "OK"
    else:
        with pytest.raises(AIProviderError):
            openai.chat(messages, tools)
    assert len(sent) == calls and "reasoning_effort" not in sent[0]


# ---- Older databases ----

@pytest.fixture
def old_database():
    """As saved before Groq was built in, and with the earlier names."""
    engine = create_engine("sqlite://", poolclass=StaticPool)
    init_database(engine)
    with engine.begin() as db:
        db.execute(text("DELETE FROM llm_providers WHERE slug = 'groq'"))
        db.execute(text("UPDATE llm_providers SET name = 'Gemini' WHERE slug = 'gemini'"))
    return engine


def upgraded(engine):
    init_database(engine)
    init_database(engine)  # running it again changes nothing
    with engine.connect() as db:
        rows = db.execute(text("SELECT slug, name, base_url, is_builtin, encrypted_api_key FROM llm_providers")).all()
    return {row.slug: row for row in rows}


def add_own_groq(engine, slug, url):
    with engine.begin() as db:
        db.execute(
            text(
                "INSERT INTO llm_providers (slug, name, api_format, base_url, encrypted_api_key, is_builtin, created_at, "
                "updated_at) VALUES (:slug, 'groq', 'openai', :url, 'saved-key', 0, '2026-01-01', '2026-01-01')"
            ),
            {"slug": slug, "url": url},
        )


def test_groq_is_added_and_names_are_updated(old_database):
    rows = upgraded(old_database)

    assert rows["gemini"].name == "Google Gemini"
    assert rows["groq"].is_builtin and rows["groq"].base_url == "https://api.groq.com/openai/v1"
    assert len(rows) == 4


def test_a_groq_provider_the_user_added_becomes_the_built_in_one(old_database):
    add_own_groq(old_database, "groq", "https://api.groq.com/openai/v1")

    row = upgraded(old_database)["groq"]

    assert row.is_builtin and row.name == "Groq" and row.encrypted_api_key == "saved-key"


@pytest.mark.parametrize("slug", ["groq", "groq-2"])
def test_a_provider_at_another_address_is_left_alone(old_database, slug):
    add_own_groq(old_database, slug, "https://proxy.example/v1")

    row = upgraded(old_database)[slug]

    assert not row.is_builtin and row.base_url == "https://proxy.example/v1"


def test_the_form_has_exactly_the_three_fields():
    from tests.test_frontend import FRONTEND_DIR

    form = (FRONTEND_DIR / "settings.html").read_text(encoding="utf-8").split("<form", 1)[1].split("</form>", 1)[0]

    assert [line.split('name="')[1].split('"')[0] for line in form.splitlines() if 'name="' in line] == [
        "provider", "api_key", "model",
    ]
    assert 'type="password"' in form
