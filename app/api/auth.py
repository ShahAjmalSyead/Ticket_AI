from fastapi import APIRouter, Depends, HTTPException, status

from app.api.access import get_auth_service, get_current_user, is_local_request, require_admin
from app.core.exceptions import EmailAlreadyRegisteredError, InvalidCredentialsError, WrongLoginOptionError
from app.models.user import Role, User
from app.schemas.auth import LoginRequest, RegisterRequest, StaffCreate, TokenResponse, UserResponse
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/register", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def register(data: RegisterRequest, service: AuthService = Depends(get_auth_service)):
    """Create a customer account. Anyone can do this. Staff accounts are made by an admin."""
    try:
        return service.create_user(data.email, data.full_name, data.password, Role.CUSTOMER)
    except EmailAlreadyRegisteredError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists")


@router.get("/first-admin")
def first_admin_needed(local: bool = Depends(is_local_request), service: AuthService = Depends(get_auth_service)):
    """Whether the sign-in page should offer to create the first admin."""
    return {"needed": local and service.needs_first_admin()}


@router.post("/first-admin", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_first_admin(
    data: RegisterRequest,
    local: bool = Depends(is_local_request),
    service: AuthService = Depends(get_auth_service),
):
    """Create the first admin. Only works while there is none, and only on the computer that runs the app."""
    if not local or not service.needs_first_admin():
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Only an administrator can create admin accounts")
    try:
        return service.create_user(data.email, data.full_name, data.password, Role.ADMIN)
    except EmailAlreadyRegisteredError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This email already has a user account. Use another email address for the admin.",
        )


@router.post("/login", response_model=TokenResponse)
def login(data: LoginRequest, service: AuthService = Depends(get_auth_service)):
    try:
        user = service.authenticate(data.email, data.password, data.portal)
    except InvalidCredentialsError:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Wrong email or password")
    except WrongLoginOptionError as exc:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail=str(exc))
    return TokenResponse(access_token=service.issue_token(user), role=user.role, full_name=user.full_name)


@router.get("/me", response_model=UserResponse)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/staff", response_model=UserResponse, status_code=status.HTTP_201_CREATED)
def create_staff(
    data: StaffCreate,
    _admin: User = Depends(require_admin),
    service: AuthService = Depends(get_auth_service),
):
    """Admins only: create an admin or another staff account. They can sign in at once if active."""
    try:
        return service.create_user(data.email, data.full_name, data.password, data.role, is_active=data.is_active)
    except EmailAlreadyRegisteredError:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="An account with this email already exists")
