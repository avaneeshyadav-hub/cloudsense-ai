"""
Authentication endpoints.

POST /signin         — primary sign-in used by the Login page
POST /auth/login     — programmatic auth endpoint (same handler)
PUT  /auth/password  — update password (protected)
"""

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.schemas.auth import (
    LoginRequest,
    LoginResponse,
    PasswordUpdateRequest,
    PasswordUpdateResponse,
)
from app.services.auth_service import authenticate, update_password

router = APIRouter()


@router.post("/signin", response_model=LoginResponse)
async def signin(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    return await authenticate(db, body.email, body.password)


@router.post("/auth/login", response_model=LoginResponse)
async def auth_login(body: LoginRequest, db: AsyncSession = Depends(get_db)):
    return await authenticate(db, body.email, body.password)


@router.put("/auth/password", response_model=PasswordUpdateResponse)
async def change_password(
    body: PasswordUpdateRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await update_password(
        db, current_user["sub"], body.currentPassword, body.newPassword
    )
