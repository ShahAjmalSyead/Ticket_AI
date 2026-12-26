from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.models.ticket import Ticket
from app.models.user import Role, User


class UserRepository:
    """The only class that reads and writes the users table."""

    def __init__(self, db: Session):
        self.db = db

    def add(self, user: User) -> User:
        self.db.add(user)
        self.db.commit()
        self.db.refresh(user)
        return user

    def save(self, user: User) -> User:
        self.db.commit()
        self.db.refresh(user)
        return user

    def list_with_ticket_counts(self, role: Role | None = None) -> list[tuple[User, int]]:
        """Every account with the number of tickets it opened (customers) or has assigned (agents)."""
        query = (
            self.db.query(User, func.count(Ticket.id))
            .outerjoin(Ticket, or_(Ticket.owner_id == User.id, Ticket.assigned_to_id == User.id))
            .group_by(User.id)
        )
        if role is not None:
            query = query.filter(User.role == role)
        return [(user, tickets) for user, tickets in query.order_by(User.full_name, User.id)]

    def get_by_id(self, user_id: int) -> User | None:
        return self.db.get(User, user_id)

    def get_by_email(self, email: str) -> User | None:
        return self.db.query(User).filter(User.email == email).first()
