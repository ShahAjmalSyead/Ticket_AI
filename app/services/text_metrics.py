"""Simple, offline quality scores for replies. They measure word overlap, not meaning (see README)."""

import re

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


# ---- Support check: does the reply stay within its sources? ----

# Real, accurate replies that rephrase their source scored 0.58 or more. Invented ones score far lower.
MIN_FAITHFULNESS = 0.4
_SOURCE_MARK = re.compile(r"\[S\d+(?:\s*,\s*S\d+)*\]")  # [S1] or [S1, S2]
# "2)" anywhere, and "2." only where a list item can start, so "within 30. Then" keeps its figure.
_LIST_NUMBER = re.compile(r"\b\d{1,2}\)\s|(?:^|(?<=[.:;]\s))\s*\d{1,2}\.\s", re.MULTILINE)
_FIGURE = re.compile(r"\d+(?:[.,:]\d+)*")


def source_marks(reply: str) -> set[int]:
    """The source numbers the reply mentions in its text."""
    return {int(number) for mark in _SOURCE_MARK.findall(reply) for number in re.findall(r"\d+", mark)}


def _figures(text: str) -> set[str]:
    """Every number in the text, except source marks like [S1] and list numbers like "2."."""
    text = _LIST_NUMBER.sub(" ", _SOURCE_MARK.sub(" ", text))
    return {re.sub(r"\.0+$", "", figure.replace(",", "")) for figure in _FIGURE.findall(text)}


def support_problems(reply: str, sources: list[str], question: str) -> list[str]:
    """Why a reply that cites sources is still not supported by them. Empty when no problem is found.

    A model can cite a real source and still add something that is not in it. Amounts, dates and
    versions do the most harm when invented, so each one must appear in a source or in the ticket.
    """
    problems = []
    unknown = _figures(reply) - _figures(" ".join([*sources, question]))
    if unknown:
        problems.append(f"The reply mentions figures that its sources do not: {', '.join(sorted(unknown))}.")
    if faithfulness(_SOURCE_MARK.sub(" ", reply), sources) < MIN_FAITHFULNESS:
        problems.append("Most of the reply is not found in the sources it cites.")
    return problems
