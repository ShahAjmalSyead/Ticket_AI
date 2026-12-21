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


@pytest.mark.parametrize("page", PAGES)
def test_every_page_and_its_files_are_served(client, page):
    response = client.get(f"/{page}")

    assert response.status_code == 200
    linked = re.findall(r'(?:href|src)="([^"]+)"', response.text)
    assert "css/app.css" in linked and "js/layout.js" in linked
    for path in linked:
        assert client.get(f"/{path}").status_code == 200, path


def test_every_page_is_in_the_navigation_once():
    navigation = (FRONTEND_DIR / "js" / "layout.js").read_text(encoding="utf-8")

    assert sorted(re.findall(r'\["([\w-]+\.html)"', navigation)) == PAGES


def test_scripts_have_a_javascript_type(client):
    # Browsers refuse to run a module script that is served with any other type.
    assert "javascript" in client.get("/js/layout.js").headers["content-type"]


@pytest.mark.parametrize("page", PAGES)
def test_scripts_only_use_elements_that_their_page_has(page):
    html = (FRONTEND_DIR / page).read_text(encoding="utf-8")
    script = re.search(r'src="(js/pages/[^"]+)"', html).group(1)
    code = (FRONTEND_DIR / script).read_text(encoding="utf-8")

    used = set(re.findall(r'\$\("([\w-]+)"\)|(?:show|clear)Message\("([\w-]+)"', code))
    ids = set(re.findall(r'id="([\w-]+)"', html))
    assert {a or b for a, b in used} <= ids
