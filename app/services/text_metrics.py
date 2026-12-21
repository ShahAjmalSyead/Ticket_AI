"""Simple, offline quality scores for replies. They measure word overlap, not meaning (see README)."""

from app.services.text_processing import tokenize


def _words(text: str) -> set[str]:
    return set(tokenize(text))


def token_f1(prediction: str, reference: str) -> float:
    """Word overlap between a reply and the reference answer (0 to 1)."""
    predicted, expected = _words(prediction), _words(reference)
    if not predicted or not expected:
        return 0.0
    overlap = len(predicted & expected)
    if overlap == 0:
        return 0.0
    precision = overlap / len(predicted)
    recall = overlap / len(expected)
    return 2 * precision * recall / (precision + recall)


def coverage(question: str, answer: str) -> float:
    """Share of the question's key words that the answer mentions (relevance proxy)."""
    question_words = _words(question)
    if not question_words:
        return 0.0
    return len(question_words & _words(answer)) / len(question_words)


def faithfulness(answer: str, sources: list[str]) -> float:
    """Share of the answer's key words that appear in the cited sources (groundedness proxy)."""
    answer_words = _words(answer)
    if not answer_words:
        return 0.0
    source_words: set[str] = set()
    for source in sources:
        source_words |= _words(source)
    return len(answer_words & source_words) / len(answer_words)
