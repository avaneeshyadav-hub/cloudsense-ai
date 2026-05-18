"""
User-related Pydantic models.

Defines request/response schemas for signup, user creation, and profile
update endpoints.
"""

from typing import Annotated, Literal

from pydantic import BaseModel, EmailStr, Field

Role = Literal["Admin", "Viewer"]


class SignupRequest(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    email: EmailStr
    # bcrypt truncates input past 72 bytes; keep max_length=72 to avoid
    # silently ignored tail characters. Minimum 8 is the modern baseline.
    password: Annotated[str, Field(min_length=8, max_length=72)]


class SignupResponse(BaseModel):
    id: str
    name: str
    email: str
    role: str
    avatar: str | None = None
    createdAt: str
    token: str


class UserUpdateRequest(BaseModel):
    name: str | None = None
    email: EmailStr | None = None


class UserResponse(BaseModel):
    id: str
    name: str
    email: str
    role: str
    avatar: str | None = None
    createdAt: str


class CreateUserRequest(BaseModel):
    name: Annotated[str, Field(min_length=1, max_length=100)]
    email: EmailStr
    password: Annotated[str, Field(min_length=8, max_length=72)]
    role: Role = "Viewer"
