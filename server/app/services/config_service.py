"""
Cloud provider configuration service.

Per-user CRUD for provider configurations. AWS uses STS AssumeRole to validate
access before storing credentials. Temporary STS credentials are encrypted at rest.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re

import boto3
from botocore.exceptions import ClientError

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import settings
from app.db.encryption import DecryptionError, decrypt_credentials, encrypt_credentials
from app.models.cloud_config import CloudConfiguration

logger = logging.getLogger(__name__)

VALID_PROVIDERS = {"aws", "azure", "gcp"}
_ARN_RE = re.compile(r"^arn:aws:iam::\d{12}:role/.+$")

_STS_MAX_DURATION = 43200  # 12 hours
_STS_FALLBACK_DURATION = 3600  # 1 hour


def _validate_provider(provider_name: str) -> str:
    provider = provider_name.lower()
    if provider not in VALID_PROVIDERS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Unknown provider '{provider_name}'. Must be one of: {', '.join(sorted(VALID_PROVIDERS))}",
        )
    return provider


def _redact(config: dict) -> dict:
    redacted = {}
    for key, val in config.items():
        if isinstance(val, str) and len(val) > 4:
            redacted[key] = val[:4] + "****"
        elif isinstance(val, dict):
            # For nested dicts (e.g. GCP serviceAccountJson) redact every value.
            redacted[key] = {k: "****" for k in val}
        else:
            redacted[key] = "****"
    return redacted


# Azure tenantId, clientId, and subscriptionId are public identifiers (and the
# UI needs to show the resolved subscription list to confirm auto-discovery
# worked). Only clientSecret is actually sensitive.
_AZURE_PUBLIC_KEYS = {"tenantId", "clientId", "subscriptionId", "subscriptionIds"}


def _redact_azure(config: dict) -> dict:
    redacted: dict = {}
    for key, val in config.items():
        if key in _AZURE_PUBLIC_KEYS:
            redacted[key] = val
        elif isinstance(val, str) and len(val) > 4:
            redacted[key] = val[:4] + "****"
        else:
            redacted[key] = "****"
    return redacted


# ------------------------------------------------------------------
# GCP validation
# ------------------------------------------------------------------

_GCP_REQUIRED_SA_FIELDS = ("type", "project_id", "private_key", "client_email")


def _parse_gcp_service_account(config: dict) -> dict:
    """Extract and validate the pasted service-account JSON.

    Accepts either:
      - {"serviceAccountJson": "<full json string>"}
      - {"serviceAccountJson": {<parsed dict>}}

    Returns the parsed dict ready to be re-serialised and encrypted.
    """
    raw = config.get("serviceAccountJson")
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Service account JSON is required",
        )

    if isinstance(raw, dict):
        sa = raw
    else:
        if not isinstance(raw, str):
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="Service account JSON must be a string or object",
            )
        try:
            sa = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Invalid JSON in service account key: {exc.msg}",
            ) from exc

    if not isinstance(sa, dict):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Service account JSON must decode to an object",
        )

    missing = [f for f in _GCP_REQUIRED_SA_FIELDS if not sa.get(f)]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Service account JSON is missing required field(s): {', '.join(missing)}",
        )
    if sa.get("type") != "service_account":
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only service_account key files are supported (got type="
                   f"{sa.get('type')!r})",
        )
    return sa


def _validate_gcp_credentials_live(sa: dict) -> None:
    """Make a real GCP API call to confirm the credentials are valid.

    Lists up to one Compute Engine region for the service-account's project.
    Raises HTTPException 400 on failure with the underlying error message.
    """
    # Imported lazily so the backend boot does not require GCP SDKs when the
    # user is only using AWS.
    from google.auth.exceptions import GoogleAuthError
    from google.cloud import compute_v1
    from google.oauth2 import service_account as _sa

    try:
        creds = _sa.Credentials.from_service_account_info(
            sa, scopes=["https://www.googleapis.com/auth/cloud-platform"]
        )
    except (ValueError, GoogleAuthError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid service account credentials: {exc}",
        ) from exc

    try:
        client = compute_v1.RegionsClient(credentials=creds)
        req = compute_v1.ListRegionsRequest(project=sa["project_id"], max_results=1)
        _ = next(iter(client.list(request=req)), None)
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not authenticate to GCP using the provided credentials: {exc}",
        ) from exc


async def _validate_gcp_config(config: dict) -> dict:
    """Parse, validate, and live-check GCP credentials.

    Returns a dict ready to be encrypted and stored.
    """
    sa = _parse_gcp_service_account(config)
    await asyncio.to_thread(_validate_gcp_credentials_live, sa)
    # Store as a nested dict so `GCPProvider._sa_info` can read it back.
    return {"serviceAccountJson": sa}


def _validate_aws_config(config: dict) -> tuple[str, str]:
    """Extract and validate role_arn and external_id from request config."""
    role_arn = config.get("roleArn", "").strip()
    external_id = config.get("externalId", "").strip()

    if not role_arn:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Role ARN is required",
        )
    if not _ARN_RE.match(role_arn):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid Role ARN format. Expected: arn:aws:iam::<account-id>:role/<role-name>",
        )
    if not external_id or len(external_id) < 2:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="External ID is required",
        )
    return role_arn, external_id


def _validate_azure_config(config: dict) -> None:
    """Ensure required Azure service-principal fields are present and non-empty."""
    required = ("tenantId", "clientId", "clientSecret")
    missing = [f for f in required if not str(config.get(f, "")).strip()]
    if missing:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                f"Azure configuration is missing required field(s): {', '.join(missing)}. "
                "Provide tenantId, clientId, and clientSecret."
            ),
        )


def _validate_azure_credentials_live(config: dict) -> list[str]:
    """Authenticate against Azure AD and enumerate subscription IDs.

    - If the user supplied `subscriptionId`, confirms the SP can access it and
      returns it as a single-element list.
    - Otherwise, discovers every subscription the SP has Reader access to.

    Raises HTTPException 400 when credentials are invalid, the SP has no
    access, or the Azure SDKs are not installed on the server.
    """
    try:
        from azure.core.exceptions import ClientAuthenticationError
        from azure.identity import ClientSecretCredential
        from azure.mgmt.subscription import SubscriptionClient
    except ImportError as exc:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Azure SDKs are not installed on the server. Install "
                "azure-identity, azure-mgmt-subscription and restart."
            ),
        ) from exc

    try:
        cred = ClientSecretCredential(
            tenant_id=config["tenantId"].strip(),
            client_id=config["clientId"].strip(),
            client_secret=config["clientSecret"].strip(),
        )
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid Azure Service Principal credentials: {exc}",
        ) from exc

    supplied = str(config.get("subscriptionId") or "").strip()

    try:
        sub_client = SubscriptionClient(cred)
        all_subs = [s.subscription_id for s in sub_client.subscriptions.list()]
    except ClientAuthenticationError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Azure authentication failed: {exc.message}",
        ) from exc
    except Exception as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Could not list Azure subscriptions: {exc}",
        ) from exc

    if supplied:
        if supplied not in all_subs:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    f"Service principal does not have access to subscription "
                    f"'{supplied}'. Either grant Reader access or leave the "
                    "field empty to auto-discover all accessible subscriptions."
                ),
            )
        return [supplied]

    if not all_subs:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Service principal authenticated successfully but has no "
                "subscriptions assigned. Grant the Reader role on at least one "
                "subscription before saving."
            ),
        )
    return all_subs


async def _prepare_azure_credentials(config: dict) -> dict:
    """Validate live, resolve subscription list, return creds dict ready to encrypt."""
    _validate_azure_config(config)
    sub_ids = await asyncio.to_thread(_validate_azure_credentials_live, config)
    return {
        "tenantId":        config["tenantId"].strip(),
        "clientId":        config["clientId"].strip(),
        "clientSecret":    config["clientSecret"].strip(),
        "subscriptionIds": sub_ids,
    }


def _assume_role_sync(role_arn: str, external_id: str, duration: int) -> dict:
    """Call STS AssumeRole using CloudSense's own AWS credentials."""
    sts = boto3.client(
        "sts",
        aws_access_key_id=settings.aws_access_key_id,
        aws_secret_access_key=settings.aws_secret_access_key,
    )
    return sts.assume_role(
        RoleArn=role_arn,
        RoleSessionName="cloudsense-session",
        ExternalId=external_id,
        DurationSeconds=duration,
    )


async def _assume_role(role_arn: str, external_id: str) -> dict:
    """Assume a role with fallback on duration error.

    Returns the STS Credentials dict with keys:
    AccessKeyId, SecretAccessKey, SessionToken, Expiration.
    """
    try:
        resp = await asyncio.to_thread(_assume_role_sync, role_arn, external_id, _STS_MAX_DURATION)
    except ClientError as exc:
        code = exc.response["Error"]["Code"]
        msg = exc.response["Error"]["Message"]

        if "DurationSeconds" in msg or code == "ValidationError":
            logger.info("STS 12h duration rejected, retrying with 1h for role %s", role_arn)
            try:
                resp = await asyncio.to_thread(_assume_role_sync, role_arn, external_id, _STS_FALLBACK_DURATION)
            except ClientError as retry_exc:
                raise HTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail=f"Failed to assume role: {retry_exc.response['Error']['Message']}",
                ) from retry_exc
        else:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"Failed to assume role: {msg}",
            ) from exc

    creds = resp["Credentials"]
    return {
        "accessKeyId": creds["AccessKeyId"],
        "secretAccessKey": creds["SecretAccessKey"],
        "sessionToken": creds["SessionToken"],
        "expiration": creds["Expiration"].isoformat(),
    }


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

async def list_configs(db: AsyncSession, user_id: str) -> list[dict]:
    result = await db.execute(
        select(CloudConfiguration).where(CloudConfiguration.user_id == user_id)
    )
    configs = result.scalars().all()

    items = []
    for cc in configs:
        try:
            decrypted = decrypt_credentials(cc.credentials_encrypted)
            redacted = (
                _redact_azure(decrypted) if cc.provider == "azure" else _redact(decrypted)
            )
        except DecryptionError:
            redacted = {"error": "Could not decrypt"}
        items.append({
            "provider": cc.provider,
            "config": redacted,
            "external_id": cc.external_id,
            "role_arn": cc.role_arn,
        })
    return items


async def save_config(
    db: AsyncSession,
    user_id: str,
    provider_name: str,
    config: dict,
    background_tasks=None,
) -> dict:
    provider = _validate_provider(provider_name)

    result = await db.execute(
        select(CloudConfiguration).where(
            CloudConfiguration.user_id == user_id,
            CloudConfiguration.provider == provider,
        )
    )
    if result.scalar_one_or_none() is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Configuration for {provider.upper()} already exists. Use PUT to update.",
        )

    if provider == "aws":
        role_arn, external_id = _validate_aws_config(config)
        sts_creds = await _assume_role(role_arn, external_id)
        encrypted = encrypt_credentials(sts_creds)

        cc = CloudConfiguration(
            user_id=user_id,
            provider=provider,
            role_arn=role_arn,
            external_id=external_id,
            credentials_encrypted=encrypted,
        )
    elif provider == "gcp":
        gcp_creds = await _validate_gcp_config(config)
        cc = CloudConfiguration(
            user_id=user_id,
            provider=provider,
            credentials_encrypted=encrypt_credentials(gcp_creds),
        )
    else:  # azure
        azure_creds = await _prepare_azure_credentials(config)
        cc = CloudConfiguration(
            user_id=user_id,
            provider=provider,
            credentials_encrypted=encrypt_credentials(azure_creds),
        )

    db.add(cc)
    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        err = str(exc.orig).lower() if exc.orig else ""
        if "foreign" in err:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your session is invalid. Please sign in again.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Configuration for {provider.upper()} already exists. Use PUT to update.",
        )

    if background_tasks is not None:
        from app.services.collector_service import (
            RefreshAlreadyRunningError,
            create_pending_refresh_log,
            run_background_collection,
        )

        try:
            pending_log = await create_pending_refresh_log(db, user_id, cc.id, provider)
            # Commit BEFORE scheduling the background task so the background
            # task's own DB session can see the newly inserted CloudConfiguration
            # and RefreshLog rows. FastAPI's BackgroundTasks fire before the
            # get_db() dependency finishes its auto-commit, causing the bg task
            # to race the commit and not find the config row.
            await db.commit()
            logger.info(
                "[config] triggering first background collection for user=%s config=%s log=%s",
                user_id, cc.id, pending_log.id,
            )
            background_tasks.add_task(
                run_background_collection,
                user_id,
                str(cc.id),
                str(pending_log.id),
            )
        except RefreshAlreadyRunningError:
            logger.info("[config] a refresh is already running for user=%s — skipping dispatch", user_id)
            await db.commit()

    if provider == "aws":
        redacted = _redact(sts_creds)
    elif provider == "gcp":
        redacted = _redact(gcp_creds)
    else:
        redacted = _redact_azure(azure_creds)

    return {
        "success": True,
        "message": f"{provider.upper()} configuration saved successfully",
        "provider": provider,
        "config": redacted,
        "external_id": getattr(cc, "external_id", None),
        "role_arn": getattr(cc, "role_arn", None),
    }


async def get_config(db: AsyncSession, user_id: str, provider_name: str) -> dict:
    provider = _validate_provider(provider_name)

    result = await db.execute(
        select(CloudConfiguration).where(
            CloudConfiguration.user_id == user_id,
            CloudConfiguration.provider == provider,
        )
    )
    cc = result.scalar_one_or_none()
    if cc is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"No configuration found for {provider.upper()}",
        )

    try:
        decrypted = decrypt_credentials(cc.credentials_encrypted)
    except DecryptionError:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Stored credentials could not be decrypted. The encryption key may have changed.",
        )
    redacted = _redact_azure(decrypted) if provider == "azure" else _redact(decrypted)
    return {
        "provider": provider,
        "config": redacted,
        "external_id": cc.external_id,
        "role_arn": cc.role_arn,
    }


async def update_config(
    db: AsyncSession,
    user_id: str,
    provider_name: str,
    config: dict,
    background_tasks=None,
) -> dict:
    provider = _validate_provider(provider_name)

    result = await db.execute(
        select(CloudConfiguration).where(
            CloudConfiguration.user_id == user_id,
            CloudConfiguration.provider == provider,
        )
    )
    cc = result.scalar_one_or_none()

    if provider == "aws":
        role_arn, external_id = _validate_aws_config(config)
        sts_creds = await _assume_role(role_arn, external_id)
        encrypted = encrypt_credentials(sts_creds)

        if cc is None:
            cc = CloudConfiguration(
                user_id=user_id,
                provider=provider,
                role_arn=role_arn,
                external_id=external_id,
                credentials_encrypted=encrypted,
            )
            db.add(cc)
        else:
            cc.role_arn = role_arn
            cc.external_id = external_id
            cc.credentials_encrypted = encrypted
    elif provider == "gcp":
        gcp_creds = await _validate_gcp_config(config)
        encrypted = encrypt_credentials(gcp_creds)
        if cc is None:
            cc = CloudConfiguration(
                user_id=user_id,
                provider=provider,
                credentials_encrypted=encrypted,
            )
            db.add(cc)
        else:
            cc.credentials_encrypted = encrypted
    else:  # azure
        azure_creds = await _prepare_azure_credentials(config)
        if cc is None:
            cc = CloudConfiguration(
                user_id=user_id,
                provider=provider,
                credentials_encrypted=encrypt_credentials(azure_creds),
            )
            db.add(cc)
        else:
            cc.credentials_encrypted = encrypt_credentials(azure_creds)

    try:
        await db.flush()
    except IntegrityError as exc:
        await db.rollback()
        err = str(exc.orig).lower() if exc.orig else ""
        if "foreign" in err:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Your session is invalid. Please sign in again.",
            )
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Configuration for {provider.upper()} already exists.",
        )

    # When credentials change (new role / external id), prior data may be
    # stale or from a different account — trigger a fresh background
    # collection so the dashboard reflects the new account promptly.
    if background_tasks is not None:
        from app.services.collector_service import (
            RefreshAlreadyRunningError,
            create_pending_refresh_log,
            run_background_collection,
        )

        try:
            pending_log = await create_pending_refresh_log(db, user_id, cc.id, provider)
            await db.commit()
            logger.info(
                "[config] triggering re-collection after update for user=%s config=%s log=%s",
                user_id, cc.id, pending_log.id,
            )
            background_tasks.add_task(
                run_background_collection,
                user_id,
                str(cc.id),
                str(pending_log.id),
            )
        except RefreshAlreadyRunningError:
            logger.info(
                "[config] update committed but a refresh is already running for user=%s",
                user_id,
            )
            await db.commit()

    if provider == "aws":
        redacted = _redact(sts_creds)
    elif provider == "gcp":
        redacted = _redact(gcp_creds)
    else:
        redacted = _redact_azure(azure_creds)

    return {
        "success": True,
        "message": f"{provider.upper()} configuration updated successfully",
        "provider": provider,
        "config": redacted,
        "external_id": getattr(cc, "external_id", None),
        "role_arn": getattr(cc, "role_arn", None),
    }


