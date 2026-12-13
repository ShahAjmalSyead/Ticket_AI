def test_create_ticket(client, sample_ticket):
    response = client.post("/api/tickets", json=sample_ticket)

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == 1
    assert body["customer_name"] == "Ali Khan"
    assert body["status"] == "Open"
    assert body["category"] is None  # not analyzed yet


def test_get_all_tickets(client, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)
    client.post("/api/tickets", json={**sample_ticket, "subject": "Second"})

    response = client.get("/api/tickets")

    assert response.status_code == 200
    assert len(response.json()) == 2


def test_get_ticket_by_id(client, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)

    response = client.get("/api/tickets/1")

    assert response.status_code == 200
    assert response.json()["subject"] == "Double charge"


def test_get_missing_ticket_returns_404(client):
    response = client.get("/api/tickets/999")

    assert response.status_code == 404
    assert response.json()["detail"] == "Ticket 999 not found"


def test_update_ticket_status(client, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)

    response = client.patch("/api/tickets/1", json={"status": "Resolved"})

    assert response.status_code == 200
    assert response.json()["status"] == "Resolved"
    assert response.json()["subject"] == "Double charge"  # unchanged


def test_update_missing_ticket_returns_404(client):
    response = client.patch("/api/tickets/999", json={"status": "Closed"})

    assert response.status_code == 404


def test_delete_ticket(client, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)

    response = client.delete("/api/tickets/1")

    assert response.status_code == 204
    assert client.get("/api/tickets/1").status_code == 404


def test_delete_missing_ticket_returns_404(client):
    response = client.delete("/api/tickets/999")

    assert response.status_code == 404


def test_create_with_invalid_email_returns_422(client, sample_ticket):
    response = client.post("/api/tickets", json={**sample_ticket, "customer_email": "not-an-email"})

    assert response.status_code == 422


def test_create_with_missing_field_returns_422(client, sample_ticket):
    data = dict(sample_ticket)
    del data["subject"]

    response = client.post("/api/tickets", json=data)

    assert response.status_code == 422


def test_create_with_empty_description_returns_422(client, sample_ticket):
    response = client.post("/api/tickets", json={**sample_ticket, "description": ""})

    assert response.status_code == 422


def test_update_with_invalid_status_returns_422(client, sample_ticket):
    client.post("/api/tickets", json=sample_ticket)

    response = client.patch("/api/tickets/1", json={"status": "Done"})

    assert response.status_code == 422
