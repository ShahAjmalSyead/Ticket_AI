import logging
from typing import Any

from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.models.trace import EvaluationRun, LLMTrace

logger = logging.getLogger(__name__)


class TraceRepository:
    """Reads and writes recorded AI traces."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, record: dict[str, Any]) -> LLMTrace:
        trace = LLMTrace(**record)
        self.db.add(trace)
        self.db.commit()
        self.db.refresh(trace)
        return trace

    def add_safely(self, record: dict[str, Any]) -> None:
        """Save a trace without letting a problem here hide the request's own result or error."""
        try:
            self.db.rollback()  # a failed request can leave the session unusable
            self.add(record)
        except SQLAlchemyError as exc:
            self.db.rollback()
            logger.error("Could not save a trace: %s", type(exc).__name__)

    def add_scores(self, trace_id: int, scores: dict[str, Any]) -> None:
        trace = self.get(trace_id)
        if trace is not None:
            trace.scores = {**(trace.scores or {}), **scores}
            self.db.commit()

    def get(self, trace_id: int) -> LLMTrace | None:
        return self.db.get(LLMTrace, trace_id)

    def find(self, limit: int, offset: int = 0, **filters: Any) -> list[LLMTrace]:
        """Newest first. Filters that are None are ignored."""
        wanted = {name: value for name, value in filters.items() if value is not None}
        query = self.db.query(LLMTrace).filter_by(**wanted)
        return query.order_by(LLMTrace.id.desc()).offset(offset).limit(limit).all()

    def all(self) -> list[LLMTrace]:
        return self.db.query(LLMTrace).order_by(LLMTrace.id).all()


class EvaluationRepository:
    """Reads and writes evaluation runs."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, dataset: str, summary: dict, results: list[dict]) -> EvaluationRun:
        run = EvaluationRun(
            dataset=dataset,
            case_count=len(results),
            summary=summary,
            results=results,
        )
        self.db.add(run)
        self.db.commit()
        self.db.refresh(run)
        return run

    def list(self) -> list[EvaluationRun]:
        """Newest first."""
        return self.db.query(EvaluationRun).order_by(EvaluationRun.id.desc()).all()

    def get(self, run_id: int) -> EvaluationRun | None:
        return self.db.get(EvaluationRun, run_id)
