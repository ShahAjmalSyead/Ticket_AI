from sqlalchemy.orm import Session

from app.models.workflow import WorkflowRun


class WorkflowRunRepository:
    """Reads the workflow_runs table for ticket history."""

    def __init__(self, db: Session):
        self.db = db

    def for_ticket(self, ticket_id: int) -> list[WorkflowRun]:
        return self.db.query(WorkflowRun).filter_by(ticket_id=ticket_id).order_by(WorkflowRun.created_at).all()
