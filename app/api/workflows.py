import logging
from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.encoders import jsonable_encoder
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session

from app.api.access import require_staff, require_staff_ticket, require_ticket_access
from app.api.dependencies import enforce_rate_limit, get_cache_dependency, get_embedder
from app.api.tickets import get_ai_provider, sse
from app.core.config import settings
from app.core.database import get_db
from app.core.exceptions import (
    ApprovalNotFoundError,
    TicketNotFoundError,
    TooManyPlanChangesError,
    WorkflowBusyError,
    WorkflowCannotContinueError,
    WorkflowNotAwaitingDecisionError,
    WorkflowNotFinishedError,
    WorkflowPlanChangedError,
    WorkflowRunNotFoundError,
)
from app.integrations.base import AIProvider
from app.models.user import User
from app.models.workflow import WorkflowRun
from app.repositories.knowledge_repository import KnowledgeRepository
from app.repositories.trace_repository import TraceRepository
from app.schemas.workflow import ApprovalDecision, ApprovalResponse, WorkflowDecisionRequest
from app.services.cache import CacheBackend
from app.services.embeddings import Embedder
from app.services.pricing import load_pricing
from app.services.resolved_tickets import ResolvedTicketSearch
from app.services.retrieval import HybridRetriever
from app.services.tracing import TracedProvider
from app.services.workflow_service import WorkflowService
from app.workflows.checkpoints import get_checkpointer
from app.workflows.graph import build_graph
from app.workflows.mcp_client import MCPToolClient

logger = logging.getLogger(__name__)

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
    request: Request,
    db: Session = Depends(get_db),
    provider: AIProvider = Depends(get_ai_provider),
    cache: CacheBackend = Depends(get_cache_dependency),
    embedder: Embedder = Depends(get_embedder),
    tools: MCPToolClient = Depends(get_tool_client),
) -> WorkflowService:
    retriever = HybridRetriever(
        KnowledgeRepository(db), embedder, cache, cache_ttl_seconds=settings.cache_ttl_seconds
    )
    # The address holds either the ticket or one of its runs.
    ticket_id = request.path_params.get("ticket_id")
    if ticket_id is None and (run := db.get(WorkflowRun, request.path_params.get("run_id", ""))):
        ticket_id = run.ticket_id
    pricing = load_pricing(db, settings.llm_pricing_json)
    provider = TracedProvider(provider, TraceRepository(db), "workflow", ticket_id and int(ticket_id), pricing)
    graph = build_graph(provider, retriever, get_checkpointer(), tools, ResolvedTicketSearch(db))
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
    except WorkflowBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post(
    "/tickets/{ticket_id}/stream", dependencies=[Depends(require_staff_ticket), Depends(enforce_rate_limit)]
)
def start_workflow_stream(ticket_id: int, service: WorkflowService = Depends(get_workflow_service)):
    """The same as starting a run, sent as server-sent events.

    Events: log (one line for each step, as it happens), done (the whole run), or error.
    """

    try:
        service.check_can_start(ticket_id)
    except WorkflowBusyError as exc:
        raise HTTPException(status_code=409, detail=str(exc))

    def events():
        # The 200 status is already sent by now, so a failure has to be reported as an event.
        steps = service.start_steps(ticket_id)
        try:
            while True:
                try:
                    yield sse("log", next(steps))
                except StopIteration as finished:
                    yield sse("done", jsonable_encoder(finished.value))
                    return
        except Exception as exc:
            logger.error("Streamed workflow failed: %s", type(exc).__name__)
            yield sse("error", {"detail": "The workflow could not be finished. Please try again."})

    headers = {"Cache-Control": "no-cache", "X-Accel-Buffering": "no"}
    return StreamingResponse(events(), media_type="text/event-stream", headers=headers)


@router.get("/{run_id}", dependencies=[Depends(require_run_access)])
def get_workflow(run_id: str, service: WorkflowService = Depends(get_workflow_service)):
    try:
        return service.snapshot(run_id)
    except WorkflowRunNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))


@router.get("/{run_id}/report", dependencies=[Depends(require_run_access)])
def get_workflow_report(run_id: str, service: WorkflowService = Depends(get_workflow_service)):
    """The final report of a finished run."""
    try:
        return service.report(run_id)
    except WorkflowNotFinishedError as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.get("/{run_id}/events", dependencies=[Depends(require_run_access)])
def get_workflow_events(run_id: str, service: WorkflowService = Depends(get_workflow_service)):
    """The log of the run, oldest first: which agent did what, and when. It holds no prompts or ticket text."""
    return service.snapshot(run_id)["events"]


@router.get("/{run_id}/approvals", response_model=list[ApprovalResponse], dependencies=[Depends(require_run_access)])
def list_approvals(run_id: str, service: WorkflowService = Depends(get_workflow_service)):
    """The plans of this run that were decided on, and the one that is waiting for a decision."""
    return service.approvals(run_id)


@router.post("/{run_id}/approvals/{approval_id}", dependencies=[Depends(require_run_access)])
def decide_approval(
    run_id: str,
    approval_id: int,
    body: ApprovalDecision,
    user: User = Depends(require_staff),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Decide on one plan. The same as /decision, but it always names the plan, so a newer one is never decided by mistake."""
    return _decide(user, lambda: service.decide_approval(run_id, approval_id, body.decision, user, body.note))


@router.post("/{run_id}/decision", dependencies=[Depends(require_run_access)])
def decide_workflow(
    run_id: str,
    body: WorkflowDecisionRequest,
    user: User = Depends(require_staff),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Approve or reject the proposed actions, or ask for changes. The run then resumes from its checkpoint.

    Asking for changes makes a new plan, which waits for a decision again. Nothing is changed until a plan is approved.
    """
    return _decide(user, lambda: service.decide(run_id, body.decision, user, body.note, body.plan_version))


def _decide(user: User, decide: Callable[[], dict]) -> dict:
    """The rules and errors that both ways to decide share."""
    if user.is_service:
        raise HTTPException(status_code=403, detail="Only a person can decide on a workflow run")
    try:
        return decide()
    except (WorkflowRunNotFoundError, ApprovalNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (
        WorkflowBusyError,
        WorkflowNotAwaitingDecisionError,
        WorkflowPlanChangedError,
        TooManyPlanChangesError,
    ) as exc:
        raise HTTPException(status_code=409, detail=str(exc))


@router.post("/{run_id}/continue", dependencies=[Depends(require_run_access), Depends(enforce_rate_limit)])
def continue_workflow(
    run_id: str,
    user: User = Depends(require_staff),
    service: WorkflowService = Depends(get_workflow_service),
):
    """Continue a run that was cut short by a restart, or that failed because the AI or the tool server was down.

    It goes on from the last saved step. Changes that were already made are not made again, and a plan that
    nobody approved still needs a decision.
    """
    if user.is_service:
        raise HTTPException(status_code=403, detail="Only a person can continue a workflow run")
    try:
        return service.resume(run_id, user)
    except (WorkflowRunNotFoundError, TicketNotFoundError) as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except (WorkflowBusyError, WorkflowCannotContinueError) as exc:
        raise HTTPException(status_code=409, detail=str(exc))
