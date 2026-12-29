from fastapi import APIRouter, Depends, HTTPException, Query

from app.api.access import require_admin, require_staff
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.models.user import User
from app.repositories.trace_repository import TraceRepository
from app.schemas.trace import PromptVersion, TraceDetail, TraceSummary
from app.services.metrics_service import summarize_traces
from app.services.prompts import ACTIVE_VERSIONS, PROMPTS, get_prompt

router = APIRouter(prefix="/api/llm", tags=["llm"], dependencies=[Depends(require_staff)])


@router.get("/metrics", dependencies=[Depends(require_admin)])
def llm_metrics(db: Session = Depends(get_db)):
    """Usage and performance across recorded AI requests: counts, errors, latency, tokens, cost, cache hits."""
    return summarize_traces(TraceRepository(db).all())


@router.get("/traces", response_model=list[TraceSummary])
def list_traces(
    ticket_id: int | None = None,
    operation: str | None = None,
    status: str | None = None,
    prompt_version: str | None = None,
    limit: int = Query(50, ge=1, le=200),
    offset: int = Query(0, ge=0),
    user: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    """Recorded AI requests, newest first. Agents only get those of tickets assigned to them."""
    return TraceRepository(db).find(
        limit,
        offset,
        agent_id=user.id if user.takes_tickets else None,
        ticket_id=ticket_id,
        operation=operation,
        status=status,
        prompt_version=prompt_version,
    )


@router.get("/traces/{trace_id}", response_model=TraceDetail)
def get_trace(trace_id: int, user: User = Depends(require_staff), db: Session = Depends(get_db)):
    """One AI request step by step: retrieval, reranking, tool calls and generation."""
    trace = TraceRepository(db).get(trace_id)
    if trace is None or (user.takes_tickets and not TraceRepository(db).is_for_agent(trace, user.id)):
        raise HTTPException(status_code=404, detail=f"Trace {trace_id} not found")
    return trace


@router.get("/prompts", response_model=list[PromptVersion])
def list_prompts():
    """Every prompt version, so a recorded version can be matched to its exact wording."""
    return [
        PromptVersion(
            label=get_prompt(name, version).label,
            name=name,
            version=version,
            is_active=ACTIVE_VERSIONS[name] == version,
            text=text,
        )
        for name, versions in PROMPTS.items()
        for version, text in versions.items()
    ]
