import pytest

from app.services.chunking import chunk_text


def test_short_text_is_one_chunk():
    assert chunk_text("A short note about refunds.") == ["A short note about refunds."]


def test_empty_text_gives_no_chunks():
    assert chunk_text("   \n\n   ") == []


def test_chunks_respect_the_size_limit():
    text = " ".join(f"word{i}" for i in range(1000))

    chunks = chunk_text(text, max_chars=200, overlap=20)

    assert len(chunks) > 1
    assert all(0 < len(chunk) <= 200 for chunk in chunks)


def test_every_word_appears_in_some_chunk():
    text = " ".join(f"word{i}" for i in range(500))

    chunks = chunk_text(text, max_chars=150, overlap=20)

    words_in_chunks = {word for chunk in chunks for word in chunk.split()}
    assert words_in_chunks == set(text.split())


def test_neighbouring_chunks_share_overlap():
    paragraphs = ["alpha " * 50, "beta " * 50, "gamma " * 50, "delta " * 50]
    text = "\n\n".join(p.strip() for p in paragraphs)

    chunks = chunk_text(text, max_chars=400, overlap=60)

    assert len(chunks) >= 2
    for before, after in zip(chunks, chunks[1:]):
        last_word = before.split()[-1]
        assert last_word in after.split()


def test_paragraphs_are_kept_together_when_they_fit():
    text = "First paragraph here.\n\nSecond paragraph here."

    assert chunk_text(text, max_chars=800) == [
        "First paragraph here. Second paragraph here."
    ]


def test_long_text_without_spaces_is_still_split():
    chunks = chunk_text("x" * 2000, max_chars=800, overlap=100)

    assert len(chunks) >= 3
    assert all(len(chunk) <= 800 for chunk in chunks)


@pytest.mark.parametrize("overlap", [-1, 800])
def test_invalid_overlap_is_rejected(overlap):
    with pytest.raises(ValueError):
        chunk_text("some text", max_chars=800, overlap=overlap)
