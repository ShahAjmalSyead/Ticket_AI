"""What the page header and dashboards show to the signed-in person, whatever their role."""

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.access import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.dashboard import OverviewResponse
from app.services.dashboard_service import DashboardService

router = APIRouter(prefix="/api/overview", tags=["overview"])


@router.get("", response_model=OverviewResponse)
def overview(user: User = Depends(get_current_user), db: Session = Depends(get_db)):
    """First response time, tickets that need attention, and (staff only) AI drafts waiting for review.

    It covers the same tickets as GET /api/tickets: customers their own, agents those assigned to them,
    admins all.
    """
    return DashboardService(db).overview(user)
