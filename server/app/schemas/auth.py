"""
Auth-related Pydantic models.

Defines the request body (credentials) and response body (user + token)
schemas used by the /signin and /auth/login endpoints.
"""

from typing import Annotated

from pydantic import BaseModel, EmailStr, Field


class LoginRequest(BaseModel):
    email: EmailStr
    password: Annotated[str, Field(max_length=72)]


class LoginResponse(BaseModel):
    id: str
    name: str
    email: str
    role: str
    avatar: str | None = None
    createdAt: str
    token: str


class PasswordUpdateRequest(BaseModel):
    currentPassword: Annotated[str, Field(max_length=72)]
    newPassword: Annotated[str, Field(min_length=8, max_length=72)]


class PasswordUpdateResponse(BaseModel):
    success: bool
    message: str
