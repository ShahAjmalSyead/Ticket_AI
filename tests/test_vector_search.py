"""ChromaDB, the Gemini embedder, and the search by meaning. The Gemini API itself is replaced by a fake."""

import subprocess
import sys
from contextlib import nullcontext
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient
from google.genai import errors

from app.api.dependencies import get_embedder, get_vectors
from app.core.chroma import PROJECT_ROOT, ChromaFolder
from app.core.exceptions import AIProviderError, DuplicateDocumentError, VectorStoreError
from app.integrations.gemini_embedder import GeminiEmbedder
from app.main import app, check_vectors
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.vector_repository import VectorRepository, VectorRow
from app.services.cache import MemoryCache
from app.services.knowledge_service import KnowledgeService
from app.services.retrieval import HybridRetriever
from evaluation.offline import HashingEmbedder
from tests.conftest import new_vectors
from tests.test_knowledge_api import upload
from tests.test_text_extraction import make_pdf


class MeaningEmbedder:
    """A tiny stand-in for a real model: words with the same meaning point in the same direction."""

    name, dimensions, min_similarity = "meaning", 3, 0.6
    CONCEPTS = [{"refund", "refunds", "money", "back"}, {"car", "vehicle", "automobile"}, {"password", "login"}]

    def __init__(self):
        self.embedded: list[str] = []
        self.error: Exception | None = None

    def embed_documents(self, title, texts):
        if self.error:
            raise self.error
        self.embedded += texts
        return [self._embed(text) for text in texts]

    def embed_query(self, text):
        if self.error:
            raise self.error
        return self._embed(text)

    def _embed(self, text):
        words = set(text.lower().replace(".", "").replace("?", "").split())
        return [float(len(words & concept)) + 0.01 for concept in self.CONCEPTS]


@pytest.fixture
def kb(kb_session):
    embedder, vectors = MeaningEmbedder(), new_vectors()
    vectors.dimensions = 3
    repo = KnowledgeRepository(kb_session)
    return SimpleNamespace(
        repo=repo, vectors=vectors, embedder=embedder, service=KnowledgeService(repo, vectors, embedder),
        search=HybridRetriever(repo, vectors, embedder, MemoryCache()).search,
        add=lambda text, title="Doc", kind="FAQ", name="a.txt": KnowledgeService(repo, vectors, embedder).upload(
            name, text.encode(), title, kind, "General"
        ),
    )


def row(chunk_id, vector=(1.0, 0.0), document_id=1, **metadata):
    return VectorRow(chunk_id, f"text {chunk_id}", {"document_id": document_id, **metadata}, list(vector))


# ---- ChromaDB ----

def test_vectors_are_still_there_after_a_restart(tmp_path):
    folder = ChromaFolder(tmp_path)
    VectorRepository(folder, "m", 2).upsert([row(1), row(2, (0.0, 1.0))])
    folder.close()

    # Another process, as after a real restart.
    code = (
        "import sys; from app.core.chroma import ChromaFolder; from app.repositories.vector_repository import *;"
        "f = ChromaFolder(sys.argv[1]); v = VectorRepository(f, 'm', 2);"
        "print(v.count(), list(v.search([1.0, 0.1], 1))); f.close()"
    )
    done = subprocess.run(
        [sys.executable, "-c", code, str(tmp_path)], capture_output=True, text=True, cwd=PROJECT_ROOT, timeout=100
    )
    assert done.stdout.strip() == "2 [1]", done.stderr


def test_only_one_program_may_use_the_folder(tmp_path):
    first, second = ChromaFolder(tmp_path), ChromaFolder(tmp_path, lock_wait_seconds=0)
    first.client()
    with pytest.raises(VectorStoreError, match="Another program"):
        second.client()
    first.close()
    second.client()
    second.close()


def test_saving_a_chunk_twice_replaces_it():
    vectors = new_vectors()
    vectors.upsert([row(1, title="Old")])
    vectors.upsert([row(1, (0.0, 1.0), title="New")])

    assert vectors.count() == 1
    assert vectors.stored()[1]["title"] == "New"
    assert vectors.search([0.0, 1.0], 1)[1] == pytest.approx(1.0)


def test_search_filters_by_document_type_and_category():
    vectors = new_vectors()
    vectors.upsert([
        row(1, document_id=1, document_type="FAQ", category="Billing"),
        row(2, document_id=2, document_type="Policy", category="Billing"),
        row(3, document_id=3, document_type="Product Doc", category="Account"),
    ])
    query = [1.0, 0.0]

    assert set(vectors.search(query, 9)) == {1, 2, 3}
    assert set(vectors.search(query, 9, document_id=2)) == {2}
    assert set(vectors.search(query, 9, category="Billing")) == {1, 2}
    assert set(vectors.search(query, 9, document_types=["FAQ", "Product Doc"])) == {1, 3}
    assert set(vectors.search(query, 9, category="Billing", document_types=["FAQ"])) == {1}


def test_vectors_of_different_models_are_never_mixed():
    one = new_vectors()
    other_model = VectorRepository(one.folder, one.model + "x", one.dimensions)
    other_size = VectorRepository(one.folder, one.model, 3)
    one.upsert([row(1)])

    assert (one.count(), other_model.count(), other_size.count()) == (1, 0, 0)


def test_a_vector_of_the_wrong_size_is_refused():
    vectors = new_vectors()
    vectors.upsert([row(1)])
    with pytest.raises(VectorStoreError):
        vectors.upsert([row(2, (1.0, 0.0, 0.0))])


# ---- Gemini embedder ----

class FakeGemini:
    """Answers with the next item of `script`: an error, or the size of the vectors."""

    def __init__(self, *script):
        self.script, self.requests, self.models = list(script), [], self

    def embed_content(self, model, contents, config):
        self.requests.append(([c.parts[0].text for c in contents], config))
        step = self.script.pop(0) if self.script else config.output_dimensionality
        if isinstance(step, Exception):
            raise step
        return SimpleNamespace(embeddings=[SimpleNamespace(values=[1.0] * step) for _ in contents])


def api_error(code):
    kind = errors.ClientError if code < 500 else errors.ServerError
    return kind(code, {"error": {"code": code, "message": "secret-text", "status": "X"}})


def embedder_with(*script):
    waits, fake = [], FakeGemini(*script)
    return GeminiEmbedder("secret-key", client=fake, sleep=waits.append), fake, waits


def test_questions_and_documents_use_the_same_model_and_size():
    embedder, fake, _ = embedder_with()

    assert len(embedder.embed_query("Where is it?")) == 768
    assert len(embedder.embed_documents("Guide", ["a", "b"])) == 2
    assert [texts for texts, _ in fake.requests] == [
        ["task: search result | query: Where is it?"], ["title: Guide | text: a", "title: Guide | text: b"],
    ]
    assert {config.output_dimensionality for _, config in fake.requests} == {768}


def test_large_documents_are_sent_in_several_requests():
    embedder, fake, _ = embedder_with()

    assert len(embedder.embed_documents("T", ["x"] * 230)) == 230
    assert [len(texts) for texts, _ in fake.requests] == [100, 100, 30]


def test_temporary_errors_are_retried_and_rate_limits_wait_longer():
    embedder, fake, waits = embedder_with(api_error(503), api_error(429))

    assert embedder.embed_documents("T", ["x"])
    assert len(fake.requests) == 3
    assert waits[0] == 0.5 and waits[1] >= 5


def test_it_gives_up_after_the_last_retry_and_never_repeats_the_text(caplog):
    embedder, fake, _ = embedder_with(*[api_error(503)] * 9)

    with pytest.raises(AIProviderError) as failure:
        embedder.embed_documents("T", ["customer text"])
    assert len(fake.requests) == 3
    for secret in ("secret-text", "secret-key", "customer text"):
        assert secret not in str(failure.value) + caplog.text


def test_a_wrong_key_is_not_retried():
    embedder, fake, _ = embedder_with(api_error(401))
    with pytest.raises(AIProviderError):
        embedder.embed_query("x")
    assert len(fake.requests) == 1


def test_a_vector_of_an_unexpected_size_is_an_error():
    embedder, *_ = embedder_with(3, 3, 3)
    with pytest.raises(AIProviderError, match="size"):
        embedder.embed_query("x")


def test_a_missing_key_is_explained():
    with pytest.raises(AIProviderError, match="GEMINI_API_KEY"):
        GeminiEmbedder("").embed_query("x")


# ---- Documents ----

def long_text(*changed):
    return "\n\n".join(f"Part {i} {'new ' if i in changed else ''}" + "word " * 150 for i in range(4))


def test_a_document_that_cannot_be_embedded_is_not_saved(kb):
    kb.embedder.error = AIProviderError("down")
    with pytest.raises(AIProviderError):
        kb.add("Some text.")
    assert kb.repo.get_all() == [] and kb.vectors.count() == 0


def test_no_vectors_stay_when_postgresql_cannot_save(kb, monkeypatch):
    def fail(self):
        raise RuntimeError("database down")

    monkeypatch.setattr(KnowledgeRepository, "commit", fail)
    with pytest.raises(RuntimeError):
        kb.add("Some text.")
    assert kb.repo.get_all() == [] and kb.vectors.count() == 0


def test_the_same_text_is_not_stored_twice(kb):
    kb.add("Some text.", title="First")
    with pytest.raises(DuplicateDocumentError, match="First"):
        kb.add("Some text.", title="Second", name="b.txt")
    assert len(kb.repo.get_all()) == 1 and kb.vectors.count() == 1


def test_an_update_keeps_the_ids_and_embeds_only_changed_chunks(kb):
    document = kb.add(long_text())
    ids = [chunk.id for chunk in document.chunks]
    kb.embedder.embedded.clear()

    kb.service.update(document.id, "a.txt", long_text(1).encode())

    assert [chunk.id for chunk in document.chunks] == ids
    assert 0 < len(kb.embedder.embedded) < len(ids)
    assert kb.vectors.stored().keys() == set(ids)


def test_a_shorter_file_removes_the_chunks_that_are_gone(kb):
    document = kb.add(long_text())
    kb.service.update(document.id, "b.txt", b"Short now.")

    assert document.chunk_count == 1 and document.filename == "b.txt"
    assert kb.vectors.stored().keys() == kb.repo.chunk_ids() == {document.chunks[0].id}


def test_a_new_category_changes_the_metadata_without_new_vectors(kb):
    document = kb.add("Some text.")
    kb.embedder.embedded.clear()
    kb.service.update(document.id, category="Billing")

    assert kb.embedder.embedded == []
    assert [m["category"] for m in kb.vectors.stored(document.id).values()] == ["Billing"]


def test_a_failed_update_changes_nothing(kb):
    document = kb.add("Old text.")
    kb.embedder.error = AIProviderError("down")
    with pytest.raises(AIProviderError):
        kb.service.update(document.id, "a.txt", b"New text.")
    assert document.chunks[0].content == "Old text."


def test_deleting_a_document_deletes_its_vectors(kb):
    keep, gone = kb.add("One."), kb.add("Two.", name="b.txt")
    kb.service.delete(gone.id)
    assert {m["document_id"] for m in kb.vectors.stored().values()} == {keep.id}


def test_sync_repairs_chromadb_and_can_run_again(kb):
    first, second = kb.add("One."), kb.add("Two.", name="b.txt")
    kb.vectors.delete_document(first.id)                          # lost
    kb.vectors.upsert([row(999, (1.0, 0.0, 0.0), document_id=99)])  # left over

    report = kb.service.sync_vectors()
    again = kb.service.sync_vectors()

    assert (report.documents, report.chunks, report.embedded, report.removed) == (2, 2, 1, 1)
    assert (again.embedded, again.removed) == (0, 0)
    assert kb.vectors.stored().keys() == {first.chunks[0].id, second.chunks[0].id}


# ---- Search ----

def test_a_passage_without_any_shared_word_is_found_and_usable(kb):
    kb.add("Refunds take five days.", title="Policy")
    kb.add("Reset a password here.", title="Help", name="b.txt")

    best, *rest = kb.search("I want my money").candidates

    assert best.content == "Refunds take five days."
    assert best.matched_terms == 0 and best.keyword_score == 0
    assert best.relevant and best.vector_score > 0.9
    assert not any(c.relevant for c in rest)


def test_one_ordinary_shared_word_does_not_beat_the_right_meaning(kb):
    kb.add("Refunds take five days.", title="Policy")
    kb.add("Our login page is open every morning, also today.", title="Help", name="b.txt")

    best = kb.search("I want my money before this morning is over").candidates[0]
    assert best.content == "Refunds take five days." and best.keyword_score == 0


def test_an_exact_code_wins_between_passages_with_the_same_meaning(kb):
    kb.add("The car shows fault E17.")
    kb.add("The car shows fault E42.", name="b.txt")

    assert kb.search("vehicle fault E42").candidates[0].content == "The car shows fault E42."


def test_a_question_close_to_nothing_finds_nothing(kb):
    kb.add("Reset a password here.")
    assert kb.search("automobile").candidates == []


def test_without_gemini_the_search_uses_keywords_and_does_not_cache(kb):
    kb.add("Refunds take five days.")
    kb.embedder.error = AIProviderError("down")
    result = kb.search("refunds five days")
    assert result.semantic is False and result.candidates[0].relevant

    kb.embedder.error = None
    after = kb.search("refunds five days")
    assert (after.semantic, after.cache_hit) == (True, False)
    assert kb.search("refunds five days").cache_hit is True


def test_without_chromadb_the_search_uses_keywords(kb, monkeypatch):
    kb.add("Refunds take five days.")

    def fail(self, *args):
        raise VectorStoreError("down")

    monkeypatch.setattr(VectorRepository, "_call", fail)
    result = kb.search("refunds five days")
    assert result.semantic is False and result.candidates


def test_the_same_text_in_two_documents_is_shown_once(kb):
    kb.add("Refunds take five days.")
    copy = kb.add("Something else.", name="b.txt")
    copy.chunks[0].content = "Refunds take five days."  # saved before duplicates were refused
    kb.repo.commit()
    kb.service.sync_vectors()

    assert len(kb.search("refunds").candidates) == 1


def test_search_can_be_limited_to_one_document_or_several_types(kb):
    faq = kb.add("Refunds take five days.", kind="FAQ")
    kb.add("Refunds need approval.", kind="Policy", name="b.txt")
    product = kb.add("Refunds for the product.", kind="Product Doc", name="c.txt")

    assert {c.document_id for c in kb.search("refunds", document_id=faq.id).candidates} == {faq.id}
    types = kb.search("refunds", document_type=("FAQ", "Product Doc")).candidates
    assert {c.document_id for c in types} == {faq.id, product.id}


# ---- API ----

def test_update_endpoint(client):
    upload(client, "a.txt", b"First text.")
    upload(client, "b.txt", b"Second text.")
    url = "/api/knowledge/documents"

    changed = client.patch(f"{url}/1", files={"file": ("c.txt", b"Third text.")}, data={"title": "New title"})
    assert changed.status_code == 200
    body = changed.json()
    assert (body["id"], body["title"], body["filename"], body["document_type"]) == (1, "New title", "c.txt", "Policy")
    assert body["updated_at"]

    found = client.post("/api/knowledge/search", json={"query": "third text", "document_id": 1}).json()
    assert found["semantic"] is True and found["results"][0]["excerpt"] == "Third text."
    assert client.patch(f"{url}/1", files={"file": ("c.txt", b"Second text.")}).status_code == 409
    assert client.patch(f"{url}/9", data={"title": "X"}).status_code == 404
    assert upload(client, "d.txt", b"Second text.").status_code == 409


def test_failures_are_reported_and_nothing_is_saved(client):
    class Down(HashingEmbedder):
        def embed_documents(self, title, texts):
            raise AIProviderError("Gemini is busy")

    app.dependency_overrides[get_embedder] = Down
    response = upload(client, "a.txt", b"Text.")
    assert response.status_code == 502 and "not saved" in response.json()["detail"]

    broken = VectorRepository(ChromaFolder(__file__), "m", 512)  # a file cannot be opened as a folder
    app.dependency_overrides[get_embedder] = HashingEmbedder
    app.dependency_overrides[get_vectors] = lambda: broken
    assert upload(client, "a.txt", b"Text.").status_code == 503
    assert client.get("/api/knowledge/documents").json() == []


def test_only_staff_may_update_documents(open_client):
    assert open_client.patch("/api/knowledge/documents/1", data={"title": "X"}).status_code == 401


def test_a_pdf_goes_through_the_whole_pipeline(client):
    pdf = make_pdf("Lost luggage is replaced within nine days.")

    assert upload(client, "bags.pdf", pdf, title="Bags").json()["chunk_count"] == 1
    [found] = client.post("/api/knowledge/search", json={"query": "lost luggage"}).json()["results"]
    assert found["filename"] == "bags.pdf" and "nine days" in found["excerpt"]


# ---- Startup and shutdown ----

def test_the_app_reports_chunks_without_a_vector(kb, monkeypatch, caplog):
    kb.add("One.")
    monkeypatch.setattr("app.main.SessionLocal", lambda: nullcontext(kb.repo.db))
    monkeypatch.setattr("app.main.get_vectors", lambda: kb.vectors)
    check_vectors()
    assert caplog.text == ""

    kb.vectors.delete_chunks(list(kb.repo.chunk_ids()))
    check_vectors()
    assert "1 knowledge chunks have no vector" in caplog.text


def test_the_app_starts_without_chromadb_and_closes_it_at_shutdown(kb, monkeypatch, caplog):
    folder = ChromaFolder(__file__)
    closed = []
    monkeypatch.setattr("app.main.init_database", lambda engine: None)
    monkeypatch.setattr("app.main.get_checkpointer", lambda: None)
    monkeypatch.setattr("app.main.SessionLocal", lambda: nullcontext(kb.repo.db))
    monkeypatch.setattr("app.main.get_vectors", lambda: VectorRepository(folder, "m", 3))
    monkeypatch.setattr("app.main.chroma", SimpleNamespace(close=lambda: closed.append(True)))
    with TestClient(app):
        assert "only keywords" in caplog.text and closed == []
    assert closed == [True]
