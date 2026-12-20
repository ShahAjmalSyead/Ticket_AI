import re

DEFAULT_MAX_CHARS = 800
DEFAULT_OVERLAP = 100


def chunk_text(
    text: str,
    max_chars: int = DEFAULT_MAX_CHARS,
    overlap: int = DEFAULT_OVERLAP,
) -> list[str]:
    """Split text into chunks of at most max_chars characters.

    Paragraphs are kept together when they fit. Each new chunk starts with the
    last few words of the previous one, so an idea cut at a boundary still
    appears whole in at least one chunk.
    """
    if overlap < 0 or overlap >= max_chars:
        raise ValueError("overlap must be >= 0 and smaller than max_chars")

    pieces: list[str] = []
    for paragraph in re.split(r"\n\s*\n", text):
        cleaned = " ".join(paragraph.split())
        if not cleaned:
            continue
        if len(cleaned) <= max_chars:
            pieces.append(cleaned)
        else:
            pieces.extend(_split_long(cleaned, max_chars, overlap))

    chunks: list[str] = []
    current = ""
    for piece in pieces:
        joined = f"{current} {piece}" if current else piece
        if len(joined) <= max_chars:
            current = joined
            continue
        if current:
            chunks.append(current)
        tail = _overlap_tail(current, overlap)
        candidate = f"{tail} {piece}" if tail else piece
        current = candidate if len(candidate) <= max_chars else piece

    if current:
        chunks.append(current)
    return chunks


def _split_long(text: str, max_chars: int, overlap: int) -> list[str]:
    """Cut one very long paragraph into windows, preferring to break at spaces."""
    parts: list[str] = []
    start = 0
    while start < len(text):
        end = min(start + max_chars, len(text))
        if end < len(text):
            space = text.rfind(" ", start, end)
            if space > start:
                end = space
        parts.append(text[start:end].strip())
        if end >= len(text):
            break
        # Step back by the overlap, but always move forward.
        next_start = max(end - overlap, start + 1)
        space = text.find(" ", next_start, end)
        start = space + 1 if space != -1 else next_start
    return [part for part in parts if part]


def _overlap_tail(text: str, overlap: int) -> str:
    """The last `overlap` characters of text, starting at a whole word."""
    if not text or overlap == 0:
        return ""
    tail = text[-overlap:]
    if len(tail) < len(text):
        space = tail.find(" ")
        tail = tail[space + 1 :] if space != -1 else ""
    return tail
