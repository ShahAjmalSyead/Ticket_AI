import os

# Set before the app is imported, so tests never use your real database or API key.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["GEMINI_API_KEY"] = "test-key"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.tickets import get_ai_provider  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.integrations.base import AIProvider, TicketAnalysis  # noqa: E402
from app.main import app  # noqa: E402

test_engine = create_engine(
    "sqlite://",
    connect_args={"check_same_thread": False},
    poolclass=StaticPool,
)
TestingSession = sessionmaker(bind=test_engine, autocommit=False, autoflush=False)


class FakeProvider(AIProvider):
    """Stands in for Gemini. Returns a fixed result, or raises a fixed error."""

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

    def analyze_ticket(self, subject: str, description: str) -> TicketAnalysis:
        if self.error is not None:
            raise self.error
        return self.result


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
