def test_frontend_page_is_served(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "AI Customer Support Tickets" in response.text


def test_api_still_works_with_frontend_mounted(client, sample_ticket):
    response = client.post("/api/tickets", json=sample_ticket)

    assert response.status_code == 201
