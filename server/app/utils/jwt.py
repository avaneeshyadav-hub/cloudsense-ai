"""
JWT token helpers.

Provides encode/decode functions used by the auth service and the
get_current_user dependency.
"""

from datetime import datetime, timedelta, timezone

import jwt

from app.config import settings


def encode_token(payload: dict) -> str:
    data = payload.copy()
    data["exp"] = datetime.now(timezone.utc) + timedelta(
        hours=settings.jwt_expiration_hours
    )
    data["iat"] = datetime.now(timezone.utc)
    return jwt.encode(data, settings.secret_key, algorithm=settings.jwt_algorithm)


def decode_token(token: str) -> dict:
    return jwt.decode(
        token, settings.secret_key, algorithms=[settings.jwt_algorithm]
    )
