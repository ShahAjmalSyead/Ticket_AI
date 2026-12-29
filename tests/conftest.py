import json
import socket
import tempfile
import uuid
from types import SimpleNamespace
import os

# Set before the app is imported, so tests never use your real database or API key.
os.environ["DATABASE_URL"] = "sqlite://"
os.environ["GEMINI_API_KEY"] = "test-key"
# Without a token the workflow cannot call the tool server that may be running on this computer.
os.environ["MCP_SERVER_TOKEN"] = ""
# ChromaDB writes to a temporary folder, never to your real vectors.
CHROMA_FOLDER = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
os.environ["CHROMA_PATH"] = CHROMA_FOLDER.name
from cryptography.fernet import Fernet  # noqa: E402

os.environ["ENCRYPTION_KEY"] = Fernet.generate_key().decode()  # random, test-only

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402
from sqlalchemy import create_engine  # noqa: E402
from sqlalchemy.orm import sessionmaker  # noqa: E402
from sqlalchemy.pool import StaticPool  # noqa: E402

from app.api.dependencies import get_cache_dependency, get_embedder, get_rate_limiter, get_vectors  # noqa: E402
from app.api.access import get_current_user  # noqa: E402
from app.api.tickets import get_ai_provider  # noqa: E402
from app.core.chroma import chroma  # noqa: E402
from app.core.database import Base, get_db  # noqa: E402
from app.integrations.base import AIProvider, ProviderTurn, TicketAnalysis  # noqa: E402
from app.main import app  # noqa: E402
from app.models.user import Role, User  # noqa: E402
from app.repositories.vector_repository import VectorRepository  # noqa: E402
from app.services.cache import MemoryCache  # noqa: E402
from app.services.rate_limit import SlidingWindowRateLimiter  # noqa: E402
from evaluation.offline import HashingEmbedder  # noqa: E402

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


LOCAL_HOSTS = {None, "", "localhost", "127.0.0.1", "::1", "0.0.0.0", "testserver"}


@pytest.fixture(autouse=True)
def no_internet(monkeypatch):
    """Tests may only connect to this computer, so a forgotten fake can never make a paid AI call.

    Both are needed: asyncio on Windows connects without socket.connect, but it always looks up the host.
    """
    look_up, connect = socket.getaddrinfo, socket.socket.connect

    def check(host):
        host = host.decode() if isinstance(host, bytes) else host
        if host not in LOCAL_HOSTS:
            raise OSError(f"Tests may not use the internet (tried {host})")

    def local_look_up(host, *args, **kwargs):
        check(host)
        return look_up(host, *args, **kwargs)

    def local_connect(self, address):
        if isinstance(address, tuple):
            check(address[0])
        return connect(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", local_look_up)
    monkeypatch.setattr(socket.socket, "connect", local_connect)


def new_vectors() -> VectorRepository:
    """The real ChromaDB code in the temporary folder, with an empty collection of its own."""
    return VectorRepository(chroma, f"test-{uuid.uuid4().hex}", HashingEmbedder.dimensions)


@pytest.fixture(scope="session", autouse=True)
def close_chroma():
    yield
    chroma.close()


@pytest.fixture
def fake_ai() -> FakeProvider:
    return FakeProvider()


def _install_overrides(fake_ai):
    Base.metadata.create_all(bind=test_engine)

    def override_get_db():
        db = TestingSession()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = override_get_db
    app.dependency_overrides[get_ai_provider] = lambda: fake_ai
    vectors, embedder = new_vectors(), HashingEmbedder()
    app.dependency_overrides[get_vectors] = lambda: vectors
    app.dependency_overrides[get_embedder] = lambda: embedder
    # A fresh cache and a high limit for every test, so tests never share state.
    app.dependency_overrides[get_cache_dependency] = lambda: MemoryCache()
    app.dependency_overrides[get_rate_limiter] = lambda: SlidingWindowRateLimiter(limit=10_000)


@pytest.fixture
def client(fake_ai):
    """A client that is already signed in as an admin. Most tests use it, so they can focus on tickets."""
    _install_overrides(fake_ai)
    app.dependency_overrides[get_current_user] = lambda: User(
        id=1, email="admin@test.local", full_name="Test Admin", role=Role.ADMIN, is_active=True
    )

    yield TestClient(app)

    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=test_engine)


@pytest.fixture
def open_client(fake_ai):
    """A client that is NOT signed in. Used to test sign-in and access rules."""
    _install_overrides(fake_ai)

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


@pytest.fixture
def kb_session():
    """A separate in-memory database with every table, for knowledge base tests."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine, autocommit=False, autoflush=False)()
    yield session
    session.close()
    Base.metadata.drop_all(bind=engine)
    engine.dispose()


@pytest.fixture
def seeded(kb_session):
    """The sample knowledge base (the knowledge_base folder) loaded into kb_session."""
    from app.repositories.knowledge_repository import KnowledgeRepository
    from app.services.knowledge_service import KnowledgeService
    from app.services.sample_knowledge import KNOWLEDGE_BASE_DIR, SAMPLE_DOCUMENTS

    cache = MemoryCache()
    vectors = new_vectors()
    service = KnowledgeService(KnowledgeRepository(kb_session), vectors, HashingEmbedder())
    for filename, (title, document_type, category) in SAMPLE_DOCUMENTS.items():
        data = (KNOWLEDGE_BASE_DIR / filename).read_bytes()
        service.upload(filename, data, title, document_type, category)
    return SimpleNamespace(db=kb_session, cache=cache, service=service, vectors=vectors)
