"""
Signup endpoints.

POST /signup              — self-registration (public)
PUT  /signup/{user_id}    — update own profile (protected, self-only)
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.schemas.user import (
    SignupRequest,
    SignupResponse,
    UserResponse,
    UserUpdateRequest,
)
from app.services.user_service import signup, update_user

router = APIRouter()


@router.post("/signup", response_model=SignupResponse)
async def signup_route(body: SignupRequest, db: AsyncSession = Depends(get_db)):
    return await signup(db, body.name, body.email, body.password)


@router.put("/signup/{user_id}", response_model=UserResponse)
async def update_user_route(
    user_id: str,
    body: UserUpdateRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user["sub"] != user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="You can only update your own profile",
        )
    updates = body.model_dump(exclude_unset=True)
    updates.pop("role", None)
    return await update_user(db, user_id, updates)
