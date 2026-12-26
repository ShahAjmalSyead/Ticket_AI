"""Create a support agent or admin account from the command line.

Run from the project folder:
    python scripts/create_staff.py --role admin --email you@company.com --name "Your Name"

Add --service for the account the MCP tool server signs in with (see docs/16-agent-workflow.md).

The password is typed in hidden and is never shown or stored in plain text.
"""

import argparse
import getpass
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.core.config import settings  # noqa: E402
from app.core.database import SessionLocal, engine  # noqa: E402
from app.core.exceptions import EmailAlreadyRegisteredError  # noqa: E402
from app.core.migrations import init_database  # noqa: E402
from app.models.user import Role  # noqa: E402
from app.repositories.user_repository import UserRepository  # noqa: E402
from app.services.auth_service import AuthService  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description="Create a staff account.")
    parser.add_argument("--role", choices=["support_agent", "admin"], required=True)
    parser.add_argument("--email", required=True)
    parser.add_argument("--name", required=True)
    parser.add_argument("--service", action="store_true", help="the MCP tool server's account, not a person")
    args = parser.parse_args()
    if args.service and args.role != "support_agent":
        parser.error("--service needs --role support_agent")

    password = getpass.getpass("Password (at least 8 characters): ")
    if len(password) < 8:
        print("The password must be at least 8 characters.")
        return 1

    init_database(engine)
    db = SessionLocal()
    try:
        service = AuthService(UserRepository(db), settings.secret_key, settings.access_token_hours)
        user = service.create_user(args.email, args.name, password, Role(args.role), args.service)
        print(f"Created {user.role.value} account for {user.email}")
    except EmailAlreadyRegisteredError:
        print("An account with this email already exists.")
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
