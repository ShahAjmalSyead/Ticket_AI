"""Finds earlier tickets that support already solved, as evidence for the research agent.

Only finished tickets with an answer that support sent to the customer are used. That answer was written or
approved by a person. Internal notes are left out, because they can hold unchecked AI suggestions.
"""

import re
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.redaction import redact
from app.models.activity import TicketMessage
from app.models.ticket import FINISHED_STATUSES, Ticket
from app.services.retrieval import bm25_scores
from app.services.text_processing import tokenize

NEWEST = 500  # how many finished tickets are searched
MAX_TEXT = 800  # characters of the problem, and of the answer
# How similar the problems have to be. One shared word, such as "account", says very little.
MIN_SHARED_WORDS = 2
MIN_SHARE = 0.4


@dataclass
class ResolvedTicket:
    ticket_id: int
    content: str
    score: float  # the share of the shorter problem's key words that both have, 0 to 1


class ResolvedTicketSearch:
    def __init__(self, db: Session):
        self.db = db

    def search(self, query: str, exclude_ticket_id: int, limit: int = 2) -> list[ResolvedTicket]:
        wanted = set(tokenize(query))
        answered = self.db.query(TicketMessage.ticket_id).filter(TicketMessage.from_staff.is_(True))
        tickets = (
            self.db.query(Ticket)
            .filter(Ticket.status.in_(FINISHED_STATUSES), Ticket.id != exclude_ticket_id, Ticket.id.in_(answered))
            .order_by(Ticket.id.desc())
            .limit(NEWEST)
            .all()
        )
        problems = [tokenize(f"{t.subject} {t.description}") for t in tickets]
        found = []
        for ticket, words, relevance in zip(tickets, problems, bm25_scores(list(wanted), problems)):
            shared = wanted & set(words)
            share = len(shared) / max(1, min(len(wanted), len(set(words))))
            if len(shared) >= MIN_SHARED_WORDS and share >= MIN_SHARE:
                found.append((relevance, share, ticket))
        found.sort(key=lambda item: -item[0])
        return [ResolvedTicket(t.id, self._content(t), round(share, 4)) for _, share, t in found[:limit]]

    def _content(self, ticket: Ticket) -> str:
        """The problem and support's last two answers, without the customer's name and contact details."""
        messages = (
            self.db.query(TicketMessage.body)
            .filter(TicketMessage.ticket_id == ticket.id, TicketMessage.from_staff.is_(True))
            .order_by(TicketMessage.id.desc())
            .limit(2)
            .all()
        )
        answer = "\n".join(body for (body,) in reversed(messages))
        problem = f"{ticket.subject}. {ticket.description}"
        return (
            f"Problem: {_anonymous(problem, ticket.customer_name)}\n"
            f"Answer from support: {_anonymous(answer, ticket.customer_name)}"
        )


def _anonymous(text: str, customer_name: str) -> str:
    # The email address goes first: it can contain the name.
    text = redact(text, len(text))
    for part in customer_name.split():
        if len(part) > 1:
            text = re.sub(rf"\b{re.escape(part)}\b", "[name]", text, flags=re.IGNORECASE)
    return text if len(text) <= MAX_TEXT else text[: MAX_TEXT - 3] + "..."
