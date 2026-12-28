import pytest

from app.models.ticket import TicketStatus


def test_the_new_statuses_have_their_display_names():
    assert TicketStatus.UNDER_REVIEW.value == "Under Review"
    assert TicketStatus.NEEDS_INFORMATION.value == "Needs Information"


@pytest.mark.parametrize("status", ["Under Review", "Needs Information"])
def test_staff_can_set_the_new_statuses(client, sample_ticket, status):
    ticket_id = client.post("/api/tickets", json=sample_ticket).json()["id"]

    response = client.patch(f"/api/tickets/{ticket_id}", json={"status": status})

    assert response.status_code == 200
    assert response.json()["status"] == status


def test_customers_see_the_new_statuses_on_their_ticket(open_client, sample_ticket):
    from tests.permissions.test_access import customer, make_user, sign_in
    from app.models.user import Role

    headers = customer(open_client, "ali@example.com")
    ticket_id = open_client.post(
        "/api/tickets",
        json={"customer_name": "Ali", "customer_email": "ali@example.com", "subject": "Help", "description": "Please"},
        headers=headers,
    ).json()["id"]
    make_user("admin@example.com", Role.ADMIN)
    admin = sign_in(open_client, "admin@example.com")
    open_client.patch(f"/api/tickets/{ticket_id}", json={"status": "Needs Information"}, headers=admin)

    seen = open_client.get(f"/api/tickets/{ticket_id}", headers=headers).json()
    assert seen["status"] == "Needs Information"
