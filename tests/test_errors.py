from sqlalchemy.exc import OperationalError

from app.repositories.ticket_repository import TicketRepository


def test_database_error_returns_500_without_details(client, monkeypatch):
    def broken_query(self, escalated=None, owner_id=None):
        raise OperationalError("SELECT 1", {}, Exception("connection refused on host db"))

    monkeypatch.setattr(TicketRepository, "get_all", broken_query)

    response = client.get("/api/tickets")

    assert response.status_code == 500
    assert response.json() == {"detail": "A database error occurred"}
    assert "connection refused" not in response.text
