import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.api.tickets import get_ai_provider
from app.core.config import settings
from app.core.database import Base
from app.integrations.gemini_client import GeminiProvider
from app.integrations.openai_client import OpenAIProvider

SECRET = "sk-super-secret-1234"


def config_body(name="OpenAI Mini", provider="openai", model="gpt-4.1-mini", key=SECRET):
    return {"name": name, "provider": provider, "model": model, "api_key": key}


def test_create_returns_masked_key_only(client):
    response = client.post("/api/llm/configurations", json=config_body())

    assert response.status_code == 201
    body = response.json()
    assert body["api_key_masked"] == "****1234"
    assert body["is_active"] is False
    # The real key must never appear anywhere in the response.
    assert SECRET not in response.text


def test_list_and_get_never_show_the_key(client):
    client.post("/api/llm/configurations", json=config_body("A"))
    client.post("/api/llm/configurations", json=config_body("B", provider="gemini", model="gemini-x"))

    listing = client.get("/api/llm/configurations")
    detail = client.get("/api/llm/configurations/1")

    assert [item["name"] for item in listing.json()] == ["A", "B"]
    assert detail.json()["provider"] == "openai"
    assert SECRET not in listing.text
    assert SECRET not in detail.text


def test_get_missing_configuration_returns_404(client):
    assert client.get("/api/llm/configurations/999").status_code == 404


def test_duplicate_name_is_rejected(client):
    client.post("/api/llm/configurations", json=config_body("Same"))

    response = client.post("/api/llm/configurations", json=config_body("Same"))

    assert response.status_code == 409


def test_unknown_provider_is_rejected_by_validation(client):
    response = client.post(
        "/api/llm/configurations", json=config_body(provider="mistral")
    )

    assert response.status_code == 422


def test_anthropic_configuration_can_be_saved(client):
    response = client.post(
        "/api/llm/configurations",
        json=config_body(name="Claude", provider="anthropic", model="claude-opus-5-5"),
    )

    assert response.status_code == 201
    assert response.json()["provider"] == "anthropic"


def test_update_changes_model_and_keeps_key_when_not_sent(client):
    client.post("/api/llm/configurations", json=config_body())

    response = client.put("/api/llm/configurations/1", json={"model": "gpt-4.1"})

    assert response.status_code == 200
    assert response.json()["model"] == "gpt-4.1"
    assert response.json()["api_key_masked"] == "****1234"


def test_update_replaces_key(client):
    client.post("/api/llm/configurations", json=config_body())

    response = client.put("/api/llm/configurations/1", json={"api_key": "sk-new-9999"})

    assert response.json()["api_key_masked"] == "****9999"


def test_activate_turns_off_the_previous_active_config(client):
    client.post("/api/llm/configurations", json=config_body("First"))
    client.post("/api/llm/configurations", json=config_body("Second", model="gpt-4.1"))

    client.post("/api/llm/configurations/1/activate")
    response = client.post("/api/llm/configurations/2/activate")

    assert response.json()["is_active"] is True
    assert client.get("/api/llm/configurations/1").json()["is_active"] is False
    assert client.get("/api/llm/active").json()["name"] == "Second"


def test_activate_missing_configuration_returns_404(client):
    assert client.post("/api/llm/configurations/42/activate").status_code == 404


def test_active_returns_404_when_nothing_is_saved_as_active(client):
    response = client.get("/api/llm/active")

    assert response.status_code == 404


def test_cannot_delete_the_active_configuration(client):
    client.post("/api/llm/configurations", json=config_body())
    client.post("/api/llm/configurations/1/activate")

    response = client.delete("/api/llm/configurations/1")

    assert response.status_code == 409


def test_delete_inactive_configuration(client):
    client.post("/api/llm/configurations", json=config_body())

    assert client.delete("/api/llm/configurations/1").status_code == 204
    assert client.get("/api/llm/configurations/1").status_code == 404


@pytest.fixture
def db():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    yield session
    session.close()


def test_provider_factory_uses_active_saved_config(db):
    from app.repositories.llm_config_repository import LLMConfigRepository
    from app.schemas.llm_config import LLMConfigCreate
    from app.services.llm_config_service import LLMConfigService

    service = LLMConfigService(LLMConfigRepository(db), settings.encryption_key)
    service.create(LLMConfigCreate(**config_body("Mini")))
    service.activate(service.list()[0].id)

    provider = get_ai_provider(db).primary  # the retry/fallback wrapper sits around it

    assert isinstance(provider, OpenAIProvider)
    assert provider.model == "gpt-4.1-mini"


def test_provider_factory_falls_back_to_env_when_nothing_is_active(db):
    provider = get_ai_provider(db).primary  # the retry/fallback wrapper sits around it

    assert isinstance(provider, GeminiProvider)
