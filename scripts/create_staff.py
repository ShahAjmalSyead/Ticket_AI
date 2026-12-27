"""Create a staff account from the command line. Use it for the first admin; admins
create the others on the Manage accounts page.

Run from the project folder, and answer the questions:
    python scripts/create_staff.py

Add --email and --name to skip those questions. If the email already has an account, you can give that
account the new role instead; it keeps its password.

Add --service for the account the MCP tool server signs in with (see docs/16-agent-workflow.md).

The password is typed in hidden and is never shown or stored in plain text.
"""

import argparse
import getpass
import sys
from pathlib import Path

from pydantic import EmailStr, TypeAdapter, ValidationError

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.migrations import init_database  # noqa: E402
from app.models.user import Role, User  # noqa: E402
from app.repositories.user_repository import UserRepository  # noqa: E402
from app.services.auth_service import AuthService  # noqa: E402


def change_role(users: UserRepository, user: User, role: Role, service: bool) -> int:
    """Offer to give an existing account the new role."""
    if service or user.is_service:
        print("An account with this email already exists. The MCP tool server needs an account of its own.")
        return 1
    if user.role == role and user.is_active:
        print(f"{user.email} already is an active {role.value} account.")
        return 0
    answer = input(f"{user.email} already has a {user.role.value} account. Change it to {role.value}? (yes/no): ")
    if answer.strip().lower() not in ("y", "yes"):
        print("Nothing was changed.")
        return 1
    user.role = role
    user.is_active = True
    users.save(user)
    print(f"{user.email} is now a {role.value} account. The password is still the same.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a staff account.")
    parser.add_argument("--role", choices=["admin", "support_agent"], default="admin")
    parser.add_argument("--email")
    parser.add_argument("--name")
    parser.add_argument("--service", action="store_true", help="the MCP tool server's account, not a person")
    args = parser.parse_args()
    if args.service and args.role != "support_agent":
        parser.error("--service needs --role support_agent")

    try:
        email = str(TypeAdapter(EmailStr).validate_python((args.email or input("Email: ")).strip()))
    except ValidationError:
        print("This is not a valid email address.")
        return 1

    init_database(engine)
    db = SessionLocal()
    try:
        users = UserRepository(db)
        existing = users.get_by_email(email.lower())
        if existing is not None:
            return change_role(users, existing, Role(args.role), args.service)

        name = (args.name or input("Full name: ")).strip()
        if not 1 <= len(name) <= 100:
            print("The name must have 1 to 100 characters.")
            return 1
        password = getpass.getpass("Password (at least 8 characters, hidden while you type): ")
        if not 8 <= len(password) <= 128:
            print("The password must have 8 to 128 characters.")
            return 1
        service = AuthService(users, settings.secret_key, settings.access_token_hours)
        user = service.create_user(email, name, password, Role(args.role), args.service)
        print(f"Created {user.role.value} account for {user.email}")
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
