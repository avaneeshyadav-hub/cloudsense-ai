"""
User management endpoints.

POST /users — admin-only user creation (protected)
"""

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.schemas.user import CreateUserRequest, UserResponse
from app.services.user_service import create_user

router = APIRouter()


@router.post("/users", response_model=UserResponse)
async def create_user_route(
    body: CreateUserRequest,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    if current_user.get("role") != "Admin":
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Only admins can create users",
        )
    return await create_user(db, body.name, body.email, body.password, body.role)
