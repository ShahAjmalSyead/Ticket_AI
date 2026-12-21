from typing import Any

from sqlalchemy.orm import Session

from app.models.trace import EvaluationRun, LLMTrace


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
