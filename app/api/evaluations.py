from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from app.api.access import require_staff
from app.api.dependencies import enforce_rate_limit
from app.api.tickets import get_grounded_assist
from app.core.database import get_db
from app.core.exceptions import EmptyKnowledgeBaseError
from app.repositories.trace_repository import EvaluationRepository
from app.services.evaluation_service import DEFAULT_DATASET, average_runs, run_and_store, stored_run
from app.services.grounded_assist_service import GroundedAssistService

router = APIRouter(prefix="/api/evaluations", tags=["evaluations"], dependencies=[Depends(require_staff)])


@router.post("/run", dependencies=[Depends(enforce_rate_limit)])
def run_evaluation(
    db: Session = Depends(get_db),
    service: GroundedAssistService = Depends(get_grounded_assist),
):
    """Run the RAG evaluation dataset against the current knowledge base and store the result.

    This calls the configured AI provider once per case, so it costs money on a paid provider.
    Questions the AI could not process are labelled "failed", counted in summary.failed, and not scored.
    """
    try:
        return run_and_store(db, service.retriever, service, DEFAULT_DATASET)
    except EmptyKnowledgeBaseError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/runs")
def list_runs(db: Session = Depends(get_db)):
    """Every stored run with its summary, newest first. Per-question results are in /runs/{run_id}."""
    runs = [stored_run(run) for run in EvaluationRepository(db).list()]
    return [{key: value for key, value in run.items() if key != "results"} for run in runs]


@router.get("/average")
def get_average(db: Session = Depends(get_db)):
    """The average over every question of every stored run. Failed questions have no answer scores."""
    return average_runs(EvaluationRepository(db).list())


@router.get("/runs/{run_id}")
def get_run(run_id: int, db: Session = Depends(get_db)):
    """One stored run with the result of every question."""
    run = EvaluationRepository(db).get(run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=f"Evaluation run {run_id} not found")
    return stored_run(run)
