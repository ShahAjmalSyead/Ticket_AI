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
