import json
import os

# Set before the app is imported, so tests never use your real database or API key.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["GEMINI_API_KEY"] = "test-key"
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()  # random, test-only

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.tickets import get_ai_provider  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.integrations.base import AIProvider, ProviderTurn, TicketAnalysis  # noqa: E402
from app.main import app  # noqa: E402

test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)


class FakeProvider(AIProvider):
    """Stands in for Gemini or OpenAI. Returns a fixed reply, or raises a fixed error."""

    name = "fake"
    model = "fake-model"

    def __init__(self):
        self.result = TicketAnalysis(
            category="Billing",
            priority="High",
            sentiment="Negative",
            summary="Customer was charged twice.",
            requires_escalation=True,
            suggested_response="We are sorry. We are looking into the duplicate charge.",
        )
        self.error: Exception | None = None

    def chat(self, messages, tools) -> ProviderTurn:
        if self.error is not None:
            raise self.error
        return ProviderTurn(text=json.dumps(self.result.model_dump()))


@pytest.fixture
def fake_ai() -> FakeProvider:
    return FakeProvider()


@pytest.fixture
def client(fake_ai):
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_ai_provider] = lambda: fake_ai

    yield TestClient(app)

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def sample_ticket() -> dict:
    return {
        "customer_name": "Ali Khan",
        "customer_email": "ali@example.com",
        "subject": "Double charge",
        "description": "I was charged twice for my order.",
    }
