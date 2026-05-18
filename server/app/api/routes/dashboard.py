"""
Dashboard endpoints.

GET  /dashboard         — filtered/aggregated cloud metrics (reads from DB instantly)
POST /dashboard/refresh — trigger background data refresh; returns 202 immediately
GET  /dashboard/status  — poll current refresh status
"""

import logging

from fastapi import APIRouter, BackgroundTasks, Depends, Query
from fastapi.responses import JSONResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.schemas.dashboard import DashboardResponse
from app.services.collector_service import (
    RefreshAlreadyRunningError,
    create_pending_refresh_log,
    get_refresh_status,
    run_background_collection,
)
from app.services.dashboard_service import get_dashboard_data, start_refresh

logger = logging.getLogger(__name__)
router = APIRouter()


_VALID_PROVIDERS = {"aws", "gcp", "azure"}


def _normalise_provider(provider: str | None) -> str | None:
    if not provider or provider == "all":
        return None
    prov = provider.lower()
    if prov not in _VALID_PROVIDERS:
        return None
    return prov


@router.get("/dashboard", response_model=DashboardResponse)
async def dashboard(
    timeRange: str = Query("30d", alias="timeRange"),
    service: str = Query("all"),
    region: str = Query("all"),
    provider: str | None = Query(None),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prov = _normalise_provider(provider)
    logger.info(
        "[route] GET /dashboard user=%s provider=%s",
        current_user["sub"][:8], prov,
    )
    return await get_dashboard_data(
        db,
        current_user["sub"],
        time_range=timeRange,
        service=service,
        region=region,
        provider=prov,
    )


@router.post("/dashboard/refresh")
async def dashboard_refresh(
    background_tasks: BackgroundTasks,
    provider: str | None = Query(None),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prov = _normalise_provider(provider)
    logger.info(
        "[route] POST /dashboard/refresh user=%s provider=%s",
        current_user["sub"][:8], prov,
    )
    result = await start_refresh(db, current_user["sub"], provider=prov)

    if result["status"] == "already_running":
        logger.info("[route] refresh already_running for user=%s", current_user["sub"][:8])
        return JSONResponse(status_code=202, content=result)

    try:
        pending_log = await create_pending_refresh_log(
            db, result["user_id"], result["config_id"], result.get("provider", "aws")
        )
    except RefreshAlreadyRunningError:
        return JSONResponse(
            status_code=202,
            content={"status": "already_running", "message": "A refresh is already in progress"},
        )
    # Commit BEFORE scheduling the bg task — Starlette's BackgroundTasks
    # fire before get_db() finishes its auto-commit, so the task's own
    # session would otherwise race the commit and not see the pending log.
    await db.commit()
    logger.info(
        "[route] dispatching background task for config=%s log=%s",
        result["config_id"][:8], pending_log.id,
    )
    background_tasks.add_task(
        run_background_collection,
        result["user_id"],
        result["config_id"],
        str(pending_log.id),
    )

    return JSONResponse(
        status_code=202,
        content={"status": "accepted", "message": "Data collection started in background"},
    )


@router.get("/dashboard/status")
async def dashboard_status(
    provider: str | None = Query(None),
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    prov = _normalise_provider(provider)
    logger.debug(
        "[route] GET /dashboard/status user=%s provider=%s",
        current_user["sub"][:8], prov,
    )
    return await get_refresh_status(db, current_user["sub"], provider=prov)
