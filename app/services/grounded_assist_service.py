from app.core.exceptions import AIProviderError
from app.integrations.base import AIProvider, ChatMessage
from app.repositories.trace_repository import TraceRepository
from app.schemas.assist import AssistResponse, Citation, GroundedDraft
from app.services.llm_service import parse_structured
from app.services.prompts import GROUNDED_SUPPORT, get_prompt
from app.services.retrieval import Candidate, HybridRetriever
from app.services.tracing import Trace, estimate_cost, fingerprint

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


def _served_by(provider: AIProvider) -> tuple[str, str]:
    """The provider and model that actually answered (fallback-aware)."""
    served = getattr(provider, "served_by", None)
    return served if served else (provider.name, provider.model)


class GroundedAssistService:
    """Drafts a support reply from retrieved knowledge, and only marks it as verified when it passes every check.

    Checks, in order:
      1. Retrieval: no passage shares enough key words with the ticket -> insufficient_evidence, no draft.
      2. Output: the model reply must match the schema (retried once). Otherwise -> needs_review.
      3. Citations: the reply must cite at least one source it was given. Invented numbers are dropped and flagged.
      4. Conflicts: if the model reports disagreeing sources, or confidence is low -> needs_review.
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
    ) -> AssistResponse:
        prompt = get_prompt(GROUNDED_SUPPORT)
        trace = Trace(operation="assist", ticket_id=ticket_id, prompt_version=prompt.label)
        try:
            response = self._run(trace, prompt.text, subject, description, category, document_type)
        except AIProviderError as exc:
            # The provider failed even after retries and fallback. Say so, without exposing its error.
            trace.status = "error"
            trace.error_type = type(exc).__name__
            response = self._empty(ticket_id, "needs_review", prompt.label)
            response.review_reasons = ["The AI service is unavailable. Please answer this ticket manually."]
            response.escalation_recommended = True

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
    ) -> AssistResponse:
        query = f"{subject}\n{description}"
        with trace.span("retrieval") as details:
            result = self.retriever.search(
                query, top_k=self.top_k, category=category, document_type=document_type
            )
            details.update(
                query_fingerprint=fingerprint(query),
                rewritten_query_terms=len(result.rewritten_query.split()),
                cache_hit=result.cache_hit,
                candidates=len(result.candidates),
                index_version=result.index_version,
                filters=result.filters,
            )
        with trace.span("rerank") as details:
            details["scores"] = [c.rerank_score for c in result.candidates]
            details["coverage"] = [c.coverage for c in result.candidates]

        needed_terms = min(MIN_MATCHED_TERMS, len(result.key_terms))
        sources = [
            c
            for c in result.candidates
            if c.coverage >= MIN_SOURCE_COVERAGE and c.matched_terms >= needed_terms
        ]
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
            messages = [base_message]
            if attempt > 0:
                messages.append(ChatMessage(role="user", content=RETRY_INSTRUCTION))
            with trace.span("generation") as details:
                turn = self.provider.chat(messages, [])
                provider_name, model_name = _served_by(self.provider)
                details.update(
                    provider=provider_name,
                    model=model_name,
                    attempt=attempt + 1,
                    input_tokens=turn.input_tokens,
                    output_tokens=turn.output_tokens,
                )
                trace.add_tokens(turn.input_tokens, turn.output_tokens)
            trace.provider, trace.model = provider_name, model_name
            try:
                draft = parse_structured(turn.text, GroundedDraft, "AI")
                break
            except AIProviderError:
                trace.status = "invalid_output"
                continue

        trace.estimated_cost = estimate_cost(
            self.pricing, trace.model, trace.input_tokens, trace.output_tokens
        )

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
            if any(n not in valid_numbers for n in draft.cited_sources):
                reasons.append("The reply cites sources that were not retrieved.")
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
        )

    return build
