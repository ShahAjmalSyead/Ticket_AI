from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.models.user import Role


class RegisterRequest(BaseModel):
    """Customer sign-up. Staff accounts are made by an admin."""

    full_name: str = Field(min_length=1, max_length=100)
    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class StaffCreate(RegisterRequest):
    role: Literal[Role.SUPPORT_AGENT, Role.ADMIN] = Role.SUPPORT_AGENT
    is_active: bool = True


class LoginRequest(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)
    # Which login option was used on the page. Programs that call the API can leave it out.
    portal: Literal["customer", "staff"] | None = None


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: Role
    full_name: str


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    role: Role
    is_active: bool
