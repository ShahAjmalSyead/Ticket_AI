from pathlib import Path

import pytest
from sqlalchemy import create_engine, select
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.core.database import Base
from app.models.knowledge import KnowledgeChunk
from app.repositories.knowledge_repository import KnowledgeRepository
from app.services.knowledge_service import KnowledgeService
from evaluation.offline import HashingEmbedder
from tests.conftest import new_vectors

SAMPLE_DIR = Path(__file__).resolve().parents[1] / "knowledge_base"


def upload(client, filename, content: bytes, **overrides):
    form = {"title": "Refund policy", "document_type": "Policy", "category": "Billing", **overrides}
    return client.post(
        "/api/knowledge/documents",
        files={"file": (filename, content, "application/octet-stream")},
        data=form,
    )


def test_upload_text_document_returns_metadata(client):
    response = upload(client, "refunds.txt", b"Refunds take 5 to 10 business days.")

    assert response.status_code == 201
    body = response.json()
    assert body["id"] == 1
    assert body["title"] == "Refund policy"
    assert body["filename"] == "refunds.txt"
    assert body["document_type"] == "Policy"
    assert body["category"] == "Billing"
    assert body["chunk_count"] == 1


def test_list_shows_uploaded_documents(client):
    upload(client, "a.txt", b"First document.")
    upload(client, "b.md", b"# Second document")

    listing = client.get("/api/knowledge/documents").json()

    assert [item["filename"] for item in listing] == ["a.txt", "b.md"]


def test_only_the_file_name_is_stored_not_a_folder_path(client):
    response = upload(client, "C:/Users/someone/secret/faq.txt", b"Text.")

    assert response.json()["filename"] == "faq.txt"


def test_unsupported_file_type_returns_415(client):
    response = upload(client, "photo.png", b"not really a png")

    assert response.status_code == 415


def test_empty_file_returns_422(client):
    response = upload(client, "empty.txt", b"")

    assert response.status_code == 422


def test_file_with_only_spaces_returns_422(client):
    response = upload(client, "blank.txt", b"   \n\n   ")

    assert response.status_code == 422


def test_file_over_5_mb_returns_413(client):
    response = upload(client, "huge.txt", b"a" * (5 * 1024 * 1024 + 1))

    assert response.status_code == 413


def test_invalid_document_type_returns_422(client):
    response = upload(client, "a.txt", b"Text.", document_type="Random")

    assert response.status_code == 422


def test_delete_removes_document_and_later_returns_404(client):
    upload(client, "a.txt", b"Text.")

    assert client.delete("/api/knowledge/documents/1").status_code == 204
    assert client.get("/api/knowledge/documents").json() == []
    assert client.delete("/api/knowledge/documents/1").status_code == 404


@pytest.mark.parametrize("path", sorted(SAMPLE_DIR.glob("*.md")), ids=lambda p: p.name)
def test_sample_knowledge_files_are_indexed(client, path):
    response = upload(client, path.name, path.read_bytes(), title=path.stem)

    assert response.status_code == 201
    assert response.json()["chunk_count"] >= 1


def test_deleting_a_document_deletes_its_chunks():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(bind=engine)
    db = sessionmaker(bind=engine)()
    service = KnowledgeService(KnowledgeRepository(db), new_vectors(), HashingEmbedder())
    text = "\n\n".join(f"Paragraph {i} " + "words " * 150 for i in range(6))
    document = service.upload("long.txt", text.encode(), "Long", "FAQ", "General")
    assert document.chunk_count > 1

    service.delete(document.id)

    remaining = db.scalars(select(KnowledgeChunk)).all()
    assert remaining == []
    db.close()
