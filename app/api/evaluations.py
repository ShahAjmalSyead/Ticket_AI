from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.dependencies import enforce_rate_limit
from app.api.tickets import get_grounded_assist
from app.core.database import get_db
from app.services.evaluation_service import DEFAULT_DATASET, run_and_store
from app.services.grounded_assist_service import GroundedAssistService

router = APIRouter(prefix="/api/evaluations", tags=["evaluations"])


@router.post("/run", dependencies=[Depends(enforce_rate_limit)])
def run_evaluation(
    db: Session = Depends(get_db),
    service: GroundedAssistService = Depends(get_grounded_assist),
):
    """Run the RAG evaluation dataset against the current knowledge base and store the result.

    This calls the configured AI provider once per case, so it costs money on a paid provider.
    """
    return run_and_store(db, service.retriever, service, DEFAULT_DATASET)
