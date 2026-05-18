"""
Cloud provider configuration endpoints.

GET  /configurations              — list all configured providers for user
POST /configure/{provider_name}   — add new configuration (triggers first background collection)
GET  /configure/{provider_name}   — fetch existing configuration (redacted)
PUT  /configure/{provider_name}   — update configuration
"""

from fastapi import APIRouter, BackgroundTasks, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.dependencies import get_current_user
from app.db.session import get_db
from app.schemas.config import ConfigGetResponse, ConfigRequest, ConfigResponse
from app.services.config_service import (
    get_config,
    list_configs,
    save_config,
    update_config,
)

router = APIRouter()


@router.get("/configurations")
async def list_all_configs(
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await list_configs(db, current_user["sub"])


@router.post("/configure/{provider_name}", response_model=ConfigResponse)
async def create_config(
    provider_name: str,
    body: ConfigRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await save_config(db, current_user["sub"], provider_name, body.config, background_tasks)


@router.get("/configure/{provider_name}", response_model=ConfigGetResponse)
async def fetch_config(
    provider_name: str,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await get_config(db, current_user["sub"], provider_name)


@router.put("/configure/{provider_name}", response_model=ConfigResponse)
async def edit_config(
    provider_name: str,
    body: ConfigRequest,
    background_tasks: BackgroundTasks,
    current_user: dict = Depends(get_current_user),
    db: AsyncSession = Depends(get_db),
):
    return await update_config(
        db, current_user["sub"], provider_name, body.config, background_tasks
    )
