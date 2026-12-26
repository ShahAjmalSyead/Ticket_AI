from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.access import require_staff, require_staff_ticket, require_ticket_access
from app.api.dependencies import enforce_rate_limit, get_cache_dependency, get_embedder
from app.api.tickets import get_ai_provider
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import (
    TicketNotFoundError,
    WorkflowNotAwaitingDecisionError,
    WorkflowRunNotFoundError,
)
from app.integrations.base import AIProvider
from app.models.user import User
from app.models.workflow import WorkflowRun
from app.repositories.knowledge_repository import KnowledgeRepository
from app.schemas.workflow import WorkflowDecisionRequest
from app.services.cache import CacheBackend
from app.services.embeddings import Embedder
from app.services.retrieval import HybridRetriever
from app.services.workflow_service import WorkflowService
from app.workflows.checkpoints import get_checkpointer
from app.workflows.graph import build_graph
from app.workflows.mcp_client import MCPToolClient

router = APIRouter(prefix="/api/workflows", tags=["agent workflows"], dependencies=[Depends(require_staff)])


def require_run_access(run_id: str, user: User = Depends(require_staff), db: Session = Depends(get_db)) -> None:
    """A run can be opened by whoever may open its ticket. For anyone else it does not exist."""
    run = db.get(WorkflowRun, run_id)
    if run is None:
        raise HTTPException(status_code=404, detail=str(WorkflowRunNotFoundError(run_id)))
    require_ticket_access(run.ticket_id, user, db)


def get_tool_client() -> MCPToolClient:
    """The client that calls the MCP tool server. Tests replace it with an in-process one."""
    return MCPToolClient(settings.mcp_server_url, settings.mcp_server_token, settings.mcp_timeout_seconds)


def get_workflow_service(
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    cache: CacheBackend = Depends(get_cache_dependency),
    embedder: Embedder = Depends(get_embedder),
    tools: MCPToolClient = Depends(get_tool_client),
) -> WorkflowService:
    retriever = HybridRetriever(
        KnowledgeRepository(db), embedder, cache, cache_ttl_seconds=settings.cache_ttl_seconds
    )
    graph = build_graph(provider, retriever, get_checkpointer(), tools)
    return WorkflowService(graph, db)


@router.post(
    "/tickets/{ticket_id}",
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_staff_ticket), Depends(enforce_rate_limit)],
)
def start_workflow(ticket_id: int, service: WorkflowService = Depends(get_workflow_service)):
    """Start the agents on a ticket. The run stops at the approval step if it proposes any actions."""
    try:
        return service.start(ticket_id)
    except TicketNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{run_id}", dependencies=[Depends(require_run_access)])
def get_workflow(run_id: str, service: WorkflowService = Depends(get_workflow_service)):
    try:
        return service.snapshot(run_id)
    except WorkflowRunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.post("/{run_id}/decision", dependencies=[Depends(require_run_access)])
def decide_workflow(
    run_id: str,
    body: WorkflowDecisionRequest,
    user: User = Depends(require_staff),
    service: WorkflowService = Depends(get_workflow_service),
):
    """A support agent approves or rejects the proposed actions. The run then resumes from its checkpoint."""
    if user.is_service:
        raise HTTPException(status_code=403, detail="Only a person can approve or reject a workflow run")
    try:
        return service.decide(run_id, body.decision, user.id)
    except WorkflowRunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except WorkflowNotAwaitingDecisionError as exc:
        raise HTTPException(status_code=409, detail=str(exc))
