import re

import pytest

from app.main import FRONTEND_DIR


def test_frontend_page_is_served(client):
    response = client.get("/")

    assert response.status_code == 200
    assert "text/html" in response.headers["content-type"]
    assert "AI Customer Support Tickets" in response.text


def test_api_still_works_with_frontend_mounted(client, sample_ticket):
    response = client.post("/api/tickets", json=sample_ticket)

    assert response.status_code == 201


PAGES = sorted(path.name for path in FRONTEND_DIR.glob("*.html"))
# The sign-in page is shown before anyone is signed in, so it has no navigation bar.
PUBLIC_PAGES = {"login.html"}
SIGNED_IN_PAGES = [page for page in PAGES if page not in PUBLIC_PAGES]


@pytest.mark.parametrize("page", PAGES)
def test_every_page_and_its_files_are_served(client, page):
    response = client.get(f"/{page}")

    assert response.status_code == 200
    linked = {path.split("?")[0] for path in re.findall(r'(?:href|src)="([^"]+)"', response.text)}
    assert "css/app.css" in linked
    assert ("js/layout.js" in linked) == (page not in PUBLIC_PAGES)
    for path in linked:
        assert client.get(f"/{path}").status_code == 200, path


def test_every_signed_in_page_is_in_the_navigation_once():
    navigation = (FRONTEND_DIR / "js" / "layout.js").read_text(encoding="utf-8")

    assert sorted(re.findall(r'\["([\w-]+\.html)"', navigation)) == SIGNED_IN_PAGES


def test_each_role_only_gets_its_own_pages():
    navigation = (FRONTEND_DIR / "js" / "layout.js").read_text(encoding="utf-8")
    roles = dict(re.findall(r'\["([\w-]+\.html)", .*, (\w+)\]', navigation))

    assert {page for page, who in roles.items() if who in ("CUSTOMER", "EVERYONE")} == {
        "chat.html", "my-tickets.html", "new-ticket.html",
    }
    assert {"admin.html", "users.html", "settings.html"} <= {page for page, who in roles.items() if who == "ADMIN"}
    assert roles["agent.html"] == "AGENT"


def test_scripts_have_a_javascript_type(client):
    # Browsers refuse to run a module script that is served with any other type.
    assert "javascript" in client.get("/js/layout.js").headers["content-type"]


@pytest.mark.parametrize("page", PAGES)
def test_scripts_only_use_elements_that_their_page_has(page):
    html = (FRONTEND_DIR / page).read_text(encoding="utf-8")
    script = re.search(r'src="(js/pages/[^"?]+)', html).group(1)
    code = (FRONTEND_DIR / script).read_text(encoding="utf-8")

    used = set(re.findall(r'\$\("([\w-]+)"\)|(?:show|clear)Message\("([\w-]+)"', code))
    ids = set(re.findall(r'id="([\w-]+)"', html))
    assert {a or b for a, b in used} <= ids


def test_pages_do_not_use_browser_popups():
    """Embedded browsers block them, so a button that asks first would do nothing."""
    for script in (FRONTEND_DIR / "js").rglob("*.js"):
        code = re.sub(r"//.*", "", script.read_text(encoding="utf-8"))
        assert not re.search(r"\b(confirm|alert|prompt)\(", code), script.name


def test_browsers_check_for_newer_files(client):
    """Otherwise a page can start with an old script after an update, and stay blank."""
    first = client.get("/js/common.js")
    again = client.get("/js/common.js", headers={"If-None-Match": first.headers["etag"]})
    assert first.headers["cache-control"] == again.headers["cache-control"] == "no-cache"
    assert again.status_code == 304
