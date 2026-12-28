"""The numbers on the admin and agent dashboards."""

from collections import Counter
from datetime import datetime, timedelta, timezone

from sqlalchemy import func
from sqlalchemy.orm import Session

from app.models.activity import TicketMessage
from app.models.ticket import FINISHED_STATUSES, Ticket, TicketStatus
from app.models.user import Role, User
from app.models.workflow import WorkflowRun
from app.repositories.activity_repository import ActivityRepository

DAYS = 14
RECENT_EVENTS = 15


def _utc(value: datetime) -> datetime:
    """SQLite (used in tests) returns times without a time zone. They are always UTC."""
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def _average_hours(pairs: list[tuple[datetime, datetime]]) -> float | None:
    """None when there is nothing to average, which is not the same as 0 hours."""
    if not pairs:
        return None
    total = sum((_utc(end) - _utc(start)).total_seconds() for start, end in pairs)
    return round(total / len(pairs) / 3600, 2)


class DashboardService:
    def __init__(self, db: Session):
        self.db = db

    def admin(self) -> dict:
        # Only the columns that are counted: descriptions can be long.
        rows = self.db.query(
            Ticket.status, Ticket.priority, Ticket.category, Ticket.assigned_to_id,
            Ticket.escalated_at, Ticket.created_at, Ticket.resolved_at,
        ).all()
        active = [r for r in rows if r.status not in FINISHED_STATUSES]
        statuses = Counter(r.status for r in rows)
        today = datetime.now(timezone.utc).date()
        created = Counter(_utc(r.created_at).date() for r in rows)
        days = [today - timedelta(days=n) for n in reversed(range(DAYS))]
        return {
            "total": len(rows),
            "active": len(active),
            "unassigned": sum(r.assigned_to_id is None for r in active),
            "escalated": sum(r.escalated_at is not None for r in rows),
            "average_resolution_hours": _average_hours(
                [(r.created_at, r.resolved_at) for r in rows if r.resolved_at]
            ),
            "customers": self.db.query(func.count(User.id)).filter(User.role == Role.CUSTOMER).scalar(),
            "by_status": [{"label": s.value, "count": statuses[s]} for s in TicketStatus],
            # Priority and category come from the AI analysis, so many tickets have none yet.
            "by_priority": self._count(r.priority for r in rows),
            "by_category": self._count(r.category for r in rows),
            "created_per_day": [{"day": day.isoformat(), "count": created[day]} for day in days],
            "workflows": self._workflows(),
            "agents": [self.agent(agent) for agent in self._agents()],
            "recent_activity": [
                {
                    "ticket_id": e.ticket_id,
                    "kind": e.kind,
                    "detail": e.detail,
                    "actor_name": e.actor_name,
                    "created_at": _utc(e.created_at),
                }
                for e in ActivityRepository(self.db).recent_events(RECENT_EVENTS)
            ],
        }

    def _workflows(self) -> dict:
        """How the AI agents did over all runs. Runs from before the counts were saved have no tool calls."""
        runs = self.db.query(WorkflowRun).all()
        statuses = Counter(r.current_status for r in runs)
        stats = [r.stats or {} for r in runs]
        decisions = sum((Counter(s.get("decisions", {})) for s in stats), Counter())
        tool_calls = sum(s.get("tool_calls", 0) for s in stats)
        failed_calls = sum(s.get("failed_tool_calls", 0) for s in stats)
        return {
            "total": len(runs),
            "waiting": statuses["awaiting_approval"],
            "by_status": [{"label": name, "count": n} for name, n in statuses.most_common()],
            "average_hours": _average_hours([(r.created_at, r.finished_at) for r in runs if r.finished_at]),
            "approved": decisions["approve"],
            "rejected": decisions["reject"],
            "changes_requested": decisions["request_changes"],
            "tool_calls": tool_calls,
            "tool_success_rate": round(1 - failed_calls / tool_calls, 4) if tool_calls else None,
        }

    def agent(self, agent: User) -> dict:
        """One agent's workload and performance, from the tickets assigned to them now."""
        rows = (
            self.db.query(Ticket.status, Ticket.assigned_at, Ticket.accepted_at, Ticket.resolved_at)
            .filter(Ticket.assigned_to_id == agent.id)
            .all()
        )
        week_ago = datetime.now(timezone.utc) - timedelta(days=7)
        finished = [r for r in rows if r.status in FINISHED_STATUSES]
        return {
            "id": agent.id,
            "full_name": agent.full_name,
            "is_active": agent.is_active,
            "assigned": len(rows),
            "active": len(rows) - len(finished),
            "waiting_acceptance": sum(r.accepted_at is None and r.status not in FINISHED_STATUSES for r in rows),
            "finished": len(finished),
            "finished_last_7_days": sum(
                r.resolved_at is not None and _utc(r.resolved_at) >= week_ago for r in finished
            ),
            "average_resolution_hours": _average_hours(
                # A ticket can be finished before it is assigned; that time says nothing about the agent.
                [
                    (r.assigned_at, r.resolved_at)
                    for r in finished
                    if r.assigned_at and r.resolved_at and r.resolved_at >= r.assigned_at
                ]
            ),
            "replies_sent": self.db.query(func.count(TicketMessage.id))
            .filter(TicketMessage.author_id == agent.id, TicketMessage.from_staff.is_(True))
            .scalar(),
        }

    def _agents(self) -> list[User]:
        return (
            self.db.query(User)
            .filter(User.role == Role.SUPPORT_AGENT, User.is_service.is_(False))
            .order_by(User.full_name, User.id)
            .all()
        )

    @staticmethod
    def _count(values) -> list[dict]:
        return [{"label": label or "Not analyzed", "count": n} for label, n in Counter(values).most_common()]
