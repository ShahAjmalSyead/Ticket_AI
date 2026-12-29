"""Removes secrets and contact details from text before it is written to a log or sent to the chatbot's AI."""

import re

_RULES = [
    (re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"), "[email]"),
    (re.compile(r"(?i)\bbearer\s+\S+"), "[secret]"),
    (re.compile(r"(?i)\b(password|passwd|secret|token|api[_-]?key)\b\s*[=:]\s*\S+"), r"\1=[secret]"),
    (re.compile(r"\w+://[^\s/@]+:[^\s/@]+@"), "[secret]@"),  # a user name and password inside an address
    (re.compile(r"\b(?:sk|gsk|pk|rk)[-_][\w-]{8,}|\bAIza[\w-]{10,}"), "[secret]"),
    (re.compile(r"\+?\d(?:[ -]?\d){8,}"), "[number]"),  # phone, card and account numbers
]


def redact(text: str, limit: int = 300) -> str:
    for pattern, replacement in _RULES:
        text = pattern.sub(replacement, text)
    return text if len(text) <= limit else text[: limit - 3] + "..."
