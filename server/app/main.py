"""
FastAPI application entry point.

Creates and configures the FastAPI app instance, registers routers from
the api/ package, and sets up application-level middleware (CORS, logging).

Usage:
    uvicorn app.main:app --reload --port 8010
"""

import logging
import os
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI
from sqlalchemy import select, update

from app.api.middleware import setup_middleware
from app.api.routes.security import router as security_router
from app.api.routes import auth, chat, config, dashboard, signup, users
from app.config import settings
from app.db.session import AsyncSessionLocal, engine
from app.models.refresh_log import RefreshLog
from app.models.user import User
from app.utils.password import hash_password
import app.models  # noqa: F401

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)-8s %(name)s  %(message)s")
logger = logging.getLogger(__name__)


async def _seed_users() -> None:
    """Seed an initial admin user — only in development, or when explicitly
    opted into via SEED_ADMIN_PASSWORD. Never auto-seeds a known password in
    production."""
    if not settings.is_dev and not os.getenv("SEED_ADMIN_PASSWORD"):
        logger.info("Skipping user seed (non-dev env and no SEED_ADMIN_PASSWORD set)")
        return

    admin_password = os.getenv("SEED_ADMIN_PASSWORD", "password123")
    admin_email = os.getenv("SEED_ADMIN_EMAIL", "admin@cloudsense.ai")
    admin_name = os.getenv("SEED_ADMIN_NAME", "Alex Johnson")

    async with AsyncSessionLocal() as session:
        result = await session.execute(select(User).where(User.email == admin_email))
        if result.scalar_one_or_none() is None:
            session.add(User(
                name=admin_name,
                email=admin_email,
                password_hash=hash_password(admin_password),
                role="Admin",
            ))
            logger.info("Seeded admin user %s", admin_email)
        await session.commit()


async def _cleanup_stale_refresh_logs() -> None:
    """Mark any in_progress refresh logs as failed (server restart recovery)."""
    async with AsyncSessionLocal() as session:
        result = await session.execute(
            update(RefreshLog)
            .where(RefreshLog.status == "in_progress")
            .values(status="failed", error_message="Server restarted", completed_at=datetime.now(timezone.utc))
        )
        if result.rowcount:
            logger.warning("Marked %d stale in_progress refresh logs as failed", result.rowcount)
        await session.commit()


@asynccontextmanager
async def lifespan(app: FastAPI):
    await _seed_users()
    await _cleanup_stale_refresh_logs()
    logger.info("Startup complete — seed user verified, stale logs cleaned")
    yield
    await engine.dispose()
    logger.info("Shutdown complete — engine disposed")


app = FastAPI(
    title="CloudSense AI API",
    description="Backend API for CloudSense AI cloud management platform",
    version="0.1.0",
    lifespan=lifespan,
)

setup_middleware(app)

api_prefix = "/api"

app.include_router(auth.router, prefix=api_prefix, tags=["auth"])
app.include_router(signup.router, prefix=api_prefix, tags=["signup"])
app.include_router(users.router, prefix=api_prefix, tags=["users"])
app.include_router(config.router, prefix=api_prefix, tags=["config"])
app.include_router(chat.router, prefix=api_prefix, tags=["chat"])
app.include_router(dashboard.router, prefix=api_prefix, tags=["dashboard"])
app.include_router(security_router, prefix=api_prefix, tags=["security"])


@app.get("/health")
async def health_check():
    """Lightweight liveness probe."""
    return {"status": "ok"}
