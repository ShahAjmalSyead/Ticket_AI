"""The routes where a person decides on the plan of a workflow run."""

from collections.abc import Callable

from fastapi import APIRouter, Depends, HTTPException

from app.api.access import require_staff
from app.api.agent_runs import get_workflow_service, require_run_access
from app.core.exceptions import (
    ApprovalNotFoundError,
    TooManyPlanChangesError,
    WorkflowBusyError,
    WorkflowNotAwaitingDecisionError,
    WorkflowPlanChangedError,
    WorkflowRunNotFoundError,
)
from app.models.user import User
from app.schemas.workflow import ApprovalDecision, ApprovalResponse, WorkflowDecisionRequest
from app.services.workflow_service import WorkflowService

router = APIRouter(prefix="/api/workflows", tags=["agent workflows"], dependencies=[Depends(require_staff)])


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
