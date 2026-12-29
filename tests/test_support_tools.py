import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.ticket import Ticket
from app.repositories.ticket_repository import TicketRepository
from app.services.support_tools import SupportToolExecutor


@pytest.fixture
def repo():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    session = sessionmaker(bind=engine)()
    repo = TicketRepository(session)
    repo.add(Ticket(
        customer_name="Ali Khan",
        customer_email="ali@example.com",
        subject="Double charge",
        description="Charged twice.",
        category="Billing",
    ))
    yield repo
    session.close()


def test_lookup_returns_ticket_without_customer_details(repo):
    result = SupportToolExecutor(repo)("lookup_ticket", {"ticket_id": 1})

    assert result["subject"] == "Double charge"
    assert result["category"] == "Billing"
    assert result["status"] == "Open"
    assert "customer_email" not in result
    assert "ali@example.com" not in str(result)


def test_lookup_missing_ticket_returns_error(repo):
    result = SupportToolExecutor(repo)("lookup_ticket", {"ticket_id": 999})

    assert result == {"error": "Ticket 999 not found"}


@pytest.mark.parametrize("bad_id", ["1", 1.5, True, None])
def test_lookup_rejects_non_integer_ids(repo, bad_id):
    result = SupportToolExecutor(repo)("lookup_ticket", {"ticket_id": bad_id})

    assert "error" in result


def test_unknown_tool_name_is_rejected(repo):
    result = SupportToolExecutor(repo)("drop_table", {})

    assert "error" in result


# ---- search_knowledge ----

from app.repositories.knowledge_repository import KnowledgeRepository  # noqa: E402
from evaluation.offline import HashingEmbedder  # noqa: E402
from app.services.retrieval import HybridRetriever  # noqa: E402


@pytest.fixture
def kb_executor(seeded):
    retriever = HybridRetriever(
        KnowledgeRepository(seeded.db), seeded.vectors, HashingEmbedder(), seeded.cache, cache_ttl_seconds=300
    )
    return SupportToolExecutor(TicketRepository(seeded.db), retriever)


def test_search_knowledge_returns_relevant_passages(kb_executor):
    result = kb_executor("search_knowledge", {"query": "my card payment was declined"})

    assert result["results"]
    assert result["results"][0]["filename"] == "troubleshooting_payments.md"
    assert set(result["results"][0]) == {"title", "filename", "document_type", "category", "excerpt"}


def test_search_knowledge_applies_category_filter(kb_executor):
    result = kb_executor("search_knowledge", {"query": "reset password", "category": "Billing"})

    assert all(item["category"] == "Billing" for item in result["results"])


@pytest.mark.parametrize(
    "arguments",
    [{}, {"query": ""}, {"query": 5}, {"query": "x" * 2001}, {"query": "refund", "category": "Hacking"}],
)
def test_search_knowledge_rejects_bad_arguments(kb_executor, arguments):
    assert "error" in kb_executor("search_knowledge", arguments)


def test_search_knowledge_is_unknown_without_a_retriever(repo):
    assert SupportToolExecutor(repo)("search_knowledge", {"query": "refund"}) == {
        "error": "Unknown tool: search_knowledge"
    }


def test_analysis_offers_search_tool_only_with_a_retriever(repo):
    from app.services.analysis_service import AnalysisService

    without = AnalysisService(repo, provider=None)
    with_kb = AnalysisService(repo, provider=None, retriever=object())

    assert [t.name for t in without.ai.tools] == ["lookup_ticket"]
    assert [t.name for t in with_kb.ai.tools] == ["lookup_ticket", "search_knowledge"]
