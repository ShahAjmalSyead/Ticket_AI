"""The research agent: searches the knowledge base and earlier resolved tickets for evidence."""

import time

from app.agents.events import log_event
from app.workflows.state import Evidence, WorkflowState

RESEARCH_TOP_K = 4
# Added to a ticket number, so it can never be the number of a knowledge base passage.
RESOLVED_TICKET_IDS = 1_000_000_000


def make_research_agent(retriever, resolved_tickets=None):
    """resolved_tickets: a ResolvedTicketSearch, or None to search only the knowledge base."""

    def research(state: WorkflowState) -> dict:
        started = time.monotonic()
        rounds = state.get("research_rounds", 0) + 1
        # The first search uses the whole ticket. A second one uses the words the analysis agent asked for,
        # or only the subject if nothing was found at all.
        wanted = (state.get("analysis") or {}).get("search_again_for")
        query = wanted or (state["subject"] if rounds > 1 else f"{state['subject']} {state['description']}")
        result = retriever.search(query, top_k=RESEARCH_TOP_K, use_cache=False)
        evidence = [
            Evidence(
                chunk_id=c.chunk_id,
                filename=c.filename,
                title=c.title,
                content=c.content,
                score=c.rerank_score,
            ).model_dump()
            for c in result.candidates
            if c.matched_terms > 0
        ]
        earlier = resolved_tickets.search(query, exclude_ticket_id=state["ticket_id"]) if resolved_tickets else []
        evidence += [
            Evidence(
                chunk_id=RESOLVED_TICKET_IDS + t.ticket_id,
                filename=f"ticket-{t.ticket_id}",
                title=f"Resolved ticket #{t.ticket_id}",
                content=t.content,
                score=t.score,
            ).model_dump()
            for t in earlier
        ]
        found = f"round {rounds}: {len(evidence) - len(earlier)} passages, {len(earlier)} resolved tickets"
        # New passages come first. The earlier ones stay, because they may still help.
        new = {e["chunk_id"] for e in evidence}
        evidence += [e for e in state.get("evidence", []) if e["chunk_id"] not in new]
        return {
            "research_rounds": rounds,
            "evidence": evidence,
            "analysis": None,  # the new passages need a new analysis
            "events": [log_event("research", "searched", found, started)],
        }

    return research
