"""
Pydantic schemas — request and response models.

Provides data-validation models shared across the API routes.
Keeping schemas separate from route handlers makes them reusable
and keeps endpoint code focused on logic rather than validation.
"""

from app.schemas.auth import LoginRequest, LoginResponse
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.config import ConfigGetResponse, ConfigRequest, ConfigResponse
from app.schemas.dashboard import DashboardResponse
from app.schemas.user import (
    CreateUserRequest,
    SignupRequest,
    SignupResponse,
    UserResponse,
    UserUpdateRequest,
)

__all__ = [
    "LoginRequest",
    "LoginResponse",
    "ChatRequest",
    "ChatResponse",
    "ConfigRequest",
    "ConfigResponse",
    "ConfigGetResponse",
    "DashboardResponse",
    "SignupRequest",
    "SignupResponse",
    "UserResponse",
    "UserUpdateRequest",
    "CreateUserRequest",
]
