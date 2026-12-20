from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.core.database import get_db
from app.repositories.trace_repository import TraceRepository
from app.services.metrics_service import summarize_traces

router = APIRouter(prefix="/api/llm", tags=["llm"])


@router.get("/metrics")
def llm_metrics(db: Session = Depends(get_db)):
    """Usage and performance across recorded AI requests: counts, errors, latency, tokens, cost, cache hits."""
    return summarize_traces(TraceRepository(db).all())
