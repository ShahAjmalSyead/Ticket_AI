from app.core.exceptions import EmailAlreadyRegisteredError, InvalidCredentialsError, WrongLoginOptionError
from app.core.security import create_token, hash_password, password_stamp, read_token_data, verify_password
from app.models.user import Role, User
from app.repositories.user_repository import UserRepository


class AuthService:
    """Account rules: sign-up, sign-in and checking tokens. It never touches HTTP."""

    def __init__(self, repo: UserRepository, secret_key: str, token_hours: int):
        self.repo = repo
        self.secret_key = secret_key
        self.token_hours = token_hours

    def create_user(
        self,
        email: str,
        full_name: str,
        password: str,
        role: Role,
        is_service: bool = False,
        is_active: bool = True,
    ) -> User:
        email = email.strip().lower()
        if self.repo.get_by_email(email) is not None:
            raise EmailAlreadyRegisteredError()
        return self.repo.add(
            User(
                email=email,
                full_name=full_name,
                password_hash=hash_password(password),
                role=role,
                is_service=is_service,
                is_active=is_active,
            )
        )

    def needs_first_admin(self) -> bool:
        return not self.repo.has_admin()

    def authenticate(self, email: str, password: str, portal: str | None = None) -> User:
        user = self.repo.get_by_email(email.strip().lower())
        # Check the password even for an unknown email, so the reply takes about the same time either way.
        stored = user.password_hash if user else hash_password("unused-password")
        valid = verify_password(password, stored)
        if user is None or not valid or not user.is_active:
            raise InvalidCredentialsError()
        # Checked after the password, so a stranger cannot learn what kind of account an email has.
        if portal is not None and (portal == "staff") != user.is_staff:
            raise WrongLoginOptionError(
                "This is a staff account. Use Admin / Agent Login."
                if user.is_staff
                else "This is a customer account. Use User Login."
            )
        return user

    def issue_token(self, user: User) -> str:
        return create_token(user.id, self.secret_key, self.token_hours, password_stamp(user.password_hash))

    def user_from_token(self, token: str) -> User | None:
        data = read_token_data(token, self.secret_key)
        if data is None:
            return None
        user = self.repo.get_by_id(data["uid"])
        if user is None or not user.is_active or data.get("pw") != password_stamp(user.password_hash):
            return None
        return user
