"""
User management service.

Handles signup (self-registration), profile updates, and admin user creation.
Backed by the PostgreSQL users table.
"""

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.user import User
from app.utils.jwt import encode_token
from app.utils.password import hash_password


def _safe_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "name": user.name,
        "email": user.email,
        "role": user.role,
        "avatar": user.avatar,
        "createdAt": user.created_at.isoformat(),
    }


async def signup(db: AsyncSession, name: str, email: str, password: str) -> dict:
    result = await db.execute(select(User).where(User.email == email))
    if result.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    user = User(name=name, email=email, password_hash=hash_password(password), role="Viewer")
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists",
        )

    token = encode_token({"sub": str(user.id), "email": user.email, "role": user.role})
    return {**_safe_user(user), "token": token}


async def update_user(db: AsyncSession, user_id: str, updates: dict) -> dict:
    result = await db.execute(select(User).where(User.id == user_id))
    user = result.scalar_one_or_none()

    if user is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="User not found",
        )

    if "email" in updates and updates["email"] is not None and updates["email"] != user.email:
        existing = await db.execute(select(User.id).where(User.email == updates["email"]))
        if existing.scalar_one_or_none() is not None:
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="A user with this email already exists",
            )

    for key in ("name", "email"):
        if key in updates and updates[key] is not None:
            setattr(user, key, updates[key])

    return _safe_user(user)


async def create_user(
    db: AsyncSession, name: str, email: str, password: str, role: str = "Viewer"
) -> dict:
    result = await db.execute(select(User).where(User.email == email))
    if result.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    user = User(name=name, email=email, password_hash=hash_password(password), role=role)
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A user with this email already exists",
        )

    return _safe_user(user)
