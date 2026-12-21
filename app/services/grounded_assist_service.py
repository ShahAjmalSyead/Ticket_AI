from collections.abc import Generator

from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage
from app.repositories.trace_repository import TraceRepository
from app.schemas.assist import AssistResponse, Citation, GroundedDraft
from app.services.llm_service import parse_structured
from app.services.prompts import GROUNDED_SUPPORT, get_prompt
from app.services.retrieval import Candidate, HybridRetriever
from app.services.text_metrics import coverage, faithfulness, source_marks, support_problems
from app.services.tracing import Trace

# A passage counts as a source only if it contains enough of the ticket's key words:
# at least MIN_SOURCE_COVERAGE of them, and at least MIN_MATCHED_TERMS (or all of them, for short questions).
MIN_SOURCE_COVERAGE = 0.2
MIN_MATCHED_TERMS = 2
# If the model's reply is not valid JSON, ask once more before giving up.
MAX_OUTPUT_ATTEMPTS = 2
MAX_SOURCE_CHARS = 1200
EXCERPT_CHARS = 800  # chunks are at most 800 characters, so this is the whole chunk

NO_EVIDENCE_REPLY = (
    "We could not find a confident answer in our knowledge base for this ticket. "
    "Please review it manually before replying to the customer."
)
RETRY_INSTRUCTION = (
    "Your last reply was not valid JSON with all the required keys. "
    "Reply again with ONLY the JSON object."
)


class GroundedAssistService:
    """Drafts a support reply from retrieved knowledge, and only marks it as verified when it passes every check.

    Checks, in order:
      1. Retrieval: no passage shares enough key words with the ticket -> insufficient_evidence, no draft.
      2. Output: the model reply must match the schema (retried once). Otherwise -> needs_review.
      3. Citations: the reply must cite at least one source it was given. Invented numbers are dropped and flagged.
      4. Support: figures in the reply must be in a cited source or the ticket, and most of its words must
         come from the cited sources. Otherwise -> needs_review.
      5. Conflicts: if the model reports disagreeing sources, or confidence is low -> needs_review.
    Only a reply that passes all checks is returned as suggested_response. Nothing is sent to a customer.
    """

    def __init__(
        self,
        retriever: HybridRetriever,
        provider: AIProvider,
        traces: TraceRepository,
        top_k: int = 4,
        pricing: dict | None = None,
    ):
        self.retriever = retriever
        self.provider = provider
        self.traces = traces
        self.top_k = top_k
        self.pricing = pricing or {}

    def assist(
        self,
        ticket_id: int | None,
        subject: str,
        description: str,
        category: str | None = None,
        document_type: str | None = None,
        operation: str = "assist",
    ) -> AssistResponse:
        steps = self.assist_steps(ticket_id, subject, description, category, document_type, operation)
        while True:
            try:
                next(steps)
            except StopIteration as finished:
                return finished.value

    def assist_steps(
        self,
        ticket_id: int | None,
        subject: str,
        description: str,
        category: str | None = None,
        document_type: str | None = None,
        operation: str = "assist",
    ) -> Generator[str, None, AssistResponse]:
        """The same as assist(), but yields the name of each step as it starts: searching, drafting
        and, when the first answer was unreadable, redrafting."""
        prompt = get_prompt(GROUNDED_SUPPORT)
        trace = Trace(operation, ticket_id, self.pricing, prompt_version=prompt.label)
        try:
            response = yield from self._run(trace, prompt.text, subject, description, category, document_type)
        except AIProviderError as exc:
            # The provider failed even after retries and fallback. Say so, without exposing its error.
            trace.fail(exc)
            response = self._empty(ticket_id, "needs_review", prompt.label)
            response.review_reasons = ["The AI service is unavailable. Please answer this ticket manually."]
            response.escalation_recommended = True
        except Exception as exc:
            trace.fail(exc)
            self.traces.add_safely(trace.to_record())
            raise

        saved = self.traces.add(trace.to_record())
        response.trace_id = saved.id
        return response

    def _run(
        self,
        trace: Trace,
        prompt_text: str,
        subject: str,
        description: str,
        category: str | None,
        document_type: str | None,
    ) -> Generator[str, None, AssistResponse]:
        yield "searching"
        query = f"{subject}\n{description}"
        result, passages = trace.search(
            self.retriever, query, top_k=self.top_k, category=category, document_type=document_type
        )

        needed_terms = min(MIN_MATCHED_TERMS, len(result.key_terms))
        sources = [
            c
            for c in result.candidates
            if c.coverage >= MIN_SOURCE_COVERAGE and c.matched_terms >= needed_terms
        ]
        for candidate, passage in zip(result.candidates, passages):
            passage["shown_to_model"] = candidate in sources
        has_evidence = bool(sources)
        prompt_sources = sources if has_evidence else []

        base_message = ChatMessage(
            role="user",
            content=prompt_text.format(
                subject=subject,
                description=description,
                sources=_format_sources(prompt_sources) or "(no sources were found)",
            ),
        )

        draft: GroundedDraft | None = None
        for attempt in range(MAX_OUTPUT_ATTEMPTS):
            yield "redrafting" if attempt else "drafting"
            messages = [base_message]
            if attempt > 0:
                messages.append(ChatMessage(role="user", content=RETRY_INSTRUCTION))
            turn = trace.chat(self.provider, messages, [])
            try:
                draft = parse_structured(turn.text, GroundedDraft, "AI")
                break
            except AIProviderError:
                trace.status = "invalid_output"
                continue

        retrieval_info = {
            "rewritten_query": result.rewritten_query,
            "cache_hit": result.cache_hit,
            "candidates": len(result.candidates),
            "sources_shown_to_model": len(prompt_sources),
            "index_version": result.index_version,
            "filters": result.filters,
        }
        citations_for = _citation_builder(sources)
        considered = [
            citations_for(candidate, sources.index(candidate) + 1 if candidate in sources else 0)
            for candidate in result.candidates
        ]

        if draft is None:
            response = self._empty(trace.ticket_id, "needs_review", trace.prompt_version or "")
            response.review_reasons = [
                "The AI reply could not be read as a valid answer, even after a retry. Please answer manually."
            ]
            response.escalation_recommended = True
            response.sources_considered = considered
            response.retrieval = retrieval_info
            response.provider, response.model = trace.provider, trace.model
            return response

        reasons: list[str] = []
        status: str
        suggested: str | None = None
        unverified: str | None = None

        if not has_evidence or not draft.evidence_sufficient:
            # Either no passage matched the ticket, or the model read the sources and found no answer.
            status = "insufficient_evidence"
            if has_evidence:
                reasons.append("The knowledge base does not answer this ticket.")
            else:
                reasons.append("No knowledge base passage has enough of the ticket's key words to answer it.")
            suggested = NO_EVIDENCE_REPLY
            confidence = "low"
            cited: list[int] = []
        else:
            valid_numbers = {number for number in range(1, len(sources) + 1)}
            cited = list(dict.fromkeys(n for n in draft.cited_sources if n in valid_numbers))
            confidence = draft.confidence
            if draft.conflicting_information:
                reasons.append("The retrieved sources disagree with each other.")
            if not cited:
                reasons.append("The reply does not cite any retrieved source.")
            mentioned = source_marks(draft.suggested_response) | set(draft.cited_sources)
            if not valid_numbers.issuperset(mentioned):
                reasons.append("The reply cites sources that were not retrieved.")
            if cited:
                texts = [f"{sources[n - 1].title} {sources[n - 1].content}" for n in cited]
                reasons += support_problems(draft.suggested_response, texts, query)
            if draft.confidence == "low":
                reasons.append("The model reported low confidence.")
            if reasons:
                status = "needs_review"
                unverified = draft.suggested_response
            else:
                status = "answered"
                suggested = draft.suggested_response

        trace.status = status
        cited_citations = [citations_for(sources[n - 1], n) for n in cited]
        cited_chunks = {citation.chunk_id for citation in cited_citations}
        for passage in passages:
            passage["cited"] = passage["chunk_id"] in cited_chunks
        reply = unverified or (suggested if status == "answered" else None)
        if reply:
            trace.scores = {
                "relevance": round(coverage(query, reply), 4),
                "faithfulness": round(faithfulness(reply, [c.excerpt for c in cited_citations]), 4),
            }
        escalation = status != "answered" or draft.requires_escalation or draft.priority == "Critical"
        return AssistResponse(
            ticket_id=trace.ticket_id,
            status=status,
            suggested_response=suggested,
            unverified_draft=unverified,
            category=draft.category,
            priority=draft.priority,
            sentiment=draft.sentiment,
            summary=draft.summary,
            escalation_recommended=escalation,
            review_reasons=reasons,
            confidence=confidence,
            citations=cited_citations,
            sources_considered=considered,
            retrieval=retrieval_info,
            prompt_version=trace.prompt_version or "",
            provider=trace.provider,
            model=trace.model,
            trace_id=0,  # set by assist() once the trace is saved
        )

    def _empty(self, ticket_id: int | None, status: str, prompt_version: str) -> AssistResponse:
        return AssistResponse(
            ticket_id=ticket_id,
            status=status,
            suggested_response=None,
            unverified_draft=None,
            category=None,
            priority=None,
            sentiment=None,
            summary=None,
            escalation_recommended=True,
            review_reasons=[],
            confidence=None,
            citations=[],
            sources_considered=[],
            retrieval={},
            prompt_version=prompt_version,
            provider=None,
            model=None,
            trace_id=0,
        )


def _format_sources(sources: list[Candidate]) -> str:
    lines = []
    for number, candidate in enumerate(sources, start=1):
        body = candidate.content[:MAX_SOURCE_CHARS]
        lines.append(f"[S{number}] {candidate.title} ({candidate.document_type}): {body}")
    return "\n\n".join(lines)


def _citation_builder(sources: list[Candidate]):
    def build(candidate: Candidate, number: int) -> Citation:
        return Citation(
            source_number=number,
            chunk_id=candidate.chunk_id,
            document_id=candidate.document_id,
            title=candidate.title,
            filename=candidate.filename,
            excerpt=candidate.content[:EXCERPT_CHARS],
            relevance_score=candidate.rerank_score,
        )

    return build
