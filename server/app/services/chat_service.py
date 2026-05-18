"""
Chat service.

Orchestration layer for the /chat endpoint:
  1. Fetches credentials for ALL of the user's active cloud providers from the DB.
     If DB credentials are absent for a provider, the MCP server falls back to
     its own .env keys automatically — no hard block.
  2. Passes a unified credentials map to run_unified_agent() in llm_tool_registry.
  3. The LLM sees tools from every running MCP server at once and decides which
     to call based on the user's question — no prior routing step required.

Adding a new provider:
  - Implement its MCP server + tool registration.
  - Add a _fetch_<provider>_credentials() helper below.
  - Include its result in the credentials map passed to run_unified_agent().
"""

import logging
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

# Load vars from the project-root .env (CEREBRAS_API_KEY, etc.)
# before any MCP client module is imported.
_ROOT_ENV = Path(__file__).resolve().parents[3] / ".env"
load_dotenv(_ROOT_ENV)

from app.db.encryption import DecryptionError, decrypt_credentials
from app.models.cloud_config import CloudConfiguration
from app.models.token_usage import TokenUsage
from app.services.collector_service import ensure_fresh_credentials

logger = logging.getLogger(__name__)

# ── MCP client registry ───────────────────────────────────────────────────────

_MCP_CLIENT_DIR = Path(__file__).resolve().parents[3] / "MCP" / "MCP-client"

_mcp_dir_str = str(_MCP_CLIENT_DIR)
if _mcp_dir_str not in sys.path:
    sys.path.insert(0, _mcp_dir_str)

from llm_tool_registry import run_unified_agent  # noqa: E402

# ── credential helpers ────────────────────────────────────────────────────────


async def _fetch_aws_credentials(db: AsyncSession, user_id: str) -> dict | None:
    """Fetch the user's AWS credentials, re-assuming the STS role if expired."""
    result = await db.execute(
        select(CloudConfiguration).where(
            CloudConfiguration.user_id == user_id,
            CloudConfiguration.provider == "aws",
            CloudConfiguration.is_active.is_(True),
        )
    )
    cc = result.scalar_one_or_none()
    if cc is None:
        return None
    try:
        return await ensure_fresh_credentials(db, cc)
    except Exception:
        logger.warning(
            "Could not fetch/refresh AWS credentials for user %s — falling back to .env",
            user_id, exc_info=True,
        )
        return None


async def _fetch_gcp_credentials(db: AsyncSession, user_id: str) -> dict | None:
    """
    Fetch the user's decrypted GCP service-account credentials.
    Returns {"serviceAccountJson": <dict>} or None (MCP server uses .env fallback).
    """
    result = await db.execute(
        select(CloudConfiguration).where(
            CloudConfiguration.user_id == user_id,
            CloudConfiguration.provider == "gcp",
            CloudConfiguration.is_active.is_(True),
        )
    )
    cc = result.scalar_one_or_none()
    if cc is None:
        return None
    try:
        decrypted = decrypt_credentials(cc.credentials_encrypted)
    except DecryptionError:
        logger.warning(
            "Could not decrypt GCP credentials for user %s — falling back to .env",
            user_id,
        )
        return None

    if isinstance(decrypted, dict) and "serviceAccountJson" in decrypted:
        return decrypted
    return None


async def _fetch_azure_credentials(db: AsyncSession, user_id: str) -> dict | None:
    """
    Fetch the user's decrypted Azure Service Principal credentials.

    Returns a dict with tenantId / clientId / clientSecret and the discovered
    `subscriptionIds` list. Returns None if no config exists or decryption
    fails — the Azure MCP tools surface an actionable error in that case
    (there is no mock fallback).
    """
    result = await db.execute(
        select(CloudConfiguration).where(
            CloudConfiguration.user_id == user_id,
            CloudConfiguration.provider == "azure",
            CloudConfiguration.is_active.is_(True),
        )
    )
    cc = result.scalar_one_or_none()
    if cc is None:
        return None
    try:
        return decrypt_credentials(cc.credentials_encrypted)
    except DecryptionError:
        logger.warning(
            "Could not decrypt Azure credentials for user %s — MCP tools will "
            "return an error until the user re-saves the config",
            user_id,
        )
        return None


async def _fetch_all_credentials(
    db: AsyncSession, user_id: str
) -> dict:
    """
    Fetch credentials for every supported provider and return a unified map:
        {"aws": <dict|None>, "gcp": <dict|None>, "azure": <dict|None>}

    A None value for a provider means no DB credentials were found. AWS and
    GCP MCP servers fall back to their own .env keys in that case; Azure has
    no fallback and returns an explicit error.
    """
    aws_creds   = await _fetch_aws_credentials(db, user_id)
    gcp_creds   = await _fetch_gcp_credentials(db, user_id)
    azure_creds = await _fetch_azure_credentials(db, user_id)

    logger.info(
        "chat: credentials loaded for user=%s  aws=%s  gcp=%s  azure=%s",
        user_id,
        "db" if aws_creds else "env-fallback",
        "db" if gcp_creds else "env-fallback",
        "db" if azure_creds else "missing",
    )
    return {"aws": aws_creds, "gcp": gcp_creds, "azure": azure_creds}


# ── response helpers ──────────────────────────────────────────────────────────


def _build_response(content: str) -> dict:
    return {
        "id": f"ai-{int(datetime.now(timezone.utc).timestamp() * 1000)}",
        "role": "assistant",
        "content": content,
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


# ── main entry point ──────────────────────────────────────────────────────────


async def send_message(
    message: str,
    *,
    user_id: str | None = None,
    db: AsyncSession | None = None,
) -> dict:
    """
    Orchestrate a chat turn:
      1. Fetch credentials for all active providers from the DB.
      2. Hand the query and credential map to the unified MCP agent.
      3. The agent connects to all running MCP servers, registers every tool,
         and lets the LLM decide which tools to call.
      4. Return the markdown response.
    """
    credentials: dict = {}
    if user_id and db:
        credentials = await _fetch_all_credentials(db, user_id)

    token_records: list[dict] = []
    try:
        content, token_records = await run_unified_agent(message, credentials=credentials)
    except Exception as exc:
        logger.exception("Unified agent failed for user=%s", user_id)
        err = str(exc).lower()
        if "connection" in err or "connect" in err or "timeout" in err:
            content = (
                "The chat service is temporarily unreachable. "
                "Please try again in a moment."
            )
        else:
            content = (
                "Sorry, I couldn't process that request. "
                "Please try rephrasing your question or try again shortly."
            )

    if token_records and db:
        query_id = uuid.uuid4()
        user_uuid = uuid.UUID(user_id) if isinstance(user_id, str) else user_id
        for record in token_records:
            db.add(TokenUsage(
                query_id=query_id,
                user_id=user_uuid,
                role=record["role"],
                input_tokens=record["input_tokens"],
                output_tokens=record["output_tokens"],
                total_tokens=record["total_tokens"],
            ))
        try:
            await db.commit()
        except Exception:
            logger.warning("Failed to persist token usage for user=%s", user_id, exc_info=True)
            await db.rollback()

    return _build_response(content or "(no response)")
