"""
Collector service — orchestrates cloud data collection via the provider abstraction.

Uses upsert (ON CONFLICT) for idempotent inserts instead of delete-all + reinsert.
Supports background execution via run_background_collection().
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from collections import defaultdict
from datetime import datetime, timedelta, timezone

import boto3
from botocore.exceptions import ClientError
from sqlalchemy import delete, select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

import app.providers.aws    # noqa: F401  — registers the AWS provider
import app.providers.gcp    # noqa: F401  — registers the GCP provider
import app.providers.azure  # noqa: F401  — registers the Azure provider
from app.config import settings
from app.db.encryption import decrypt_credentials, encrypt_credentials
from app.db.session import AsyncSessionLocal
from app.models.cloud_config import CloudConfiguration
from app.models.cloud_metric import CloudMetric
from app.models.refresh_log import RefreshLog
from app.providers import get_provider

logger = logging.getLogger(__name__)

_CRED_REFRESH_BUFFER = timedelta(minutes=5)
_STS_MAX_DURATION = 43200
_STS_FALLBACK_DURATION = 3600

_RETENTION_DAYS = 90


async def ensure_fresh_credentials(
    db: AsyncSession,
    config: CloudConfiguration,
) -> dict:
    """Decrypt STS temp creds and re-assume if expired or near-expiry."""
    credentials = decrypt_credentials(config.credentials_encrypted)
    expiration_str = credentials.get("expiration")

    needs_refresh = False
    if not expiration_str:
        needs_refresh = True
    else:
        try:
            expiration = datetime.fromisoformat(expiration_str)
            if expiration.tzinfo is None:
                expiration = expiration.replace(tzinfo=timezone.utc)
            if datetime.now(timezone.utc) + _CRED_REFRESH_BUFFER >= expiration:
                needs_refresh = True
        except (ValueError, TypeError):
            needs_refresh = True

    if needs_refresh and config.role_arn:
        logger.info("STS credentials expired/missing for config %s, re-assuming role", config.id)
        credentials = await _reassume_role(config.role_arn, config.external_id or "")
        config.credentials_encrypted = encrypt_credentials(credentials)
        await db.flush()

    return credentials


async def _reassume_role(role_arn: str, external_id: str) -> dict:
    """Re-assume a role using CloudSense's own AWS credentials."""

    def _call(duration: int) -> dict:
        sts = boto3.client(
            "sts",
            aws_access_key_id=settings.aws_access_key_id,
            aws_secret_access_key=settings.aws_secret_access_key,
        )
        kwargs: dict = {
            "RoleArn": role_arn,
            "RoleSessionName": "cloudsense-refresh",
            "DurationSeconds": duration,
        }
        if external_id:
            kwargs["ExternalId"] = external_id
        return sts.assume_role(**kwargs)

    try:
        resp = await asyncio.to_thread(_call, _STS_MAX_DURATION)
    except ClientError:
        resp = await asyncio.to_thread(_call, _STS_FALLBACK_DURATION)

    creds = resp["Credentials"]
    return {
        "accessKeyId": creds["AccessKeyId"],
        "secretAccessKey": creds["SecretAccessKey"],
        "sessionToken": creds["SessionToken"],
        "expiration": creds["Expiration"].isoformat(),
    }


# ------------------------------------------------------------------
# Background entry point
# ------------------------------------------------------------------

class RefreshAlreadyRunningError(Exception):
    """Raised when another refresh is already in progress for this user."""


async def create_pending_refresh_log(
    db: AsyncSession,
    user_id: str,
    config_id: str,
    provider: str,
) -> RefreshLog:
    """Create an in_progress RefreshLog row synchronously.

    Called by the API request handler BEFORE scheduling the background task, so
    that subsequent /dashboard and /dashboard/status requests immediately see
    status=in_progress without a race against the background task startup.

    A partial unique index guarantees at most one in_progress row per user at
    the DB level; if another concurrent request already inserted one, we
    raise RefreshAlreadyRunningError instead of silently creating a duplicate.
    """
    # Wrap in a SAVEPOINT so a unique-violation here does not roll back other
    # uncommitted work the caller may have staged in the same session
    # (e.g. a just-inserted CloudConfiguration row).
    savepoint = await db.begin_nested()
    log = RefreshLog(
        user_id=user_id,
        configuration_id=config_id,
        provider=provider,
        status="in_progress",
    )
    db.add(log)
    try:
        await db.flush()
    except IntegrityError:
        await savepoint.rollback()
        logger.info("[refresh-log] concurrent in_progress detected for user=%s", user_id)
        raise RefreshAlreadyRunningError()
    logger.info("[refresh-log] created in_progress log=%s user=%s config=%s", log.id, user_id, config_id)
    return log


async def run_background_collection(
    user_id: str,
    config_id: str,
    refresh_log_id: str | None = None,
) -> None:
    """Run a full collection in an independent DB session (for BackgroundTasks).

    If refresh_log_id is provided, the existing RefreshLog row is reused and
    updated in place — avoiding a race where the initial dashboard load sees
    status=idle before the background task has inserted a log row.
    """
    logger.info(
        "[bg-collect] START user=%s config=%s log=%s",
        user_id, config_id, refresh_log_id,
    )
    t0 = time.monotonic()
    async with AsyncSessionLocal() as db:
        try:
            result = await db.execute(
                select(CloudConfiguration).where(CloudConfiguration.id == config_id)
            )
            config = result.scalar_one_or_none()
            if config is None:
                logger.error("[bg-collect] config %s not found — aborting", config_id)
                if refresh_log_id:
                    await _mark_log_failed(db, refresh_log_id, "Configuration not found")
                    await db.commit()
                return

            log = await collect_and_store(db, user_id, config, refresh_log_id=refresh_log_id)
            await db.commit()
            logger.info(
                "[bg-collect] DONE user=%s in %.1fs — resources=%s metrics=%s costs=%s alerts=%s",
                user_id, time.monotonic() - t0,
                log.resources_found, log.metrics_collected, log.cost_records, log.alerts_found,
            )
        except Exception:
            await db.rollback()
            logger.exception(
                "[bg-collect] FAILED user=%s config=%s after %.1fs",
                user_id, config_id, time.monotonic() - t0,
            )
            if refresh_log_id:
                async with AsyncSessionLocal() as db2:
                    try:
                        await _mark_log_failed(db2, refresh_log_id, "Background collection failed")
                        await db2.commit()
                    except Exception:
                        logger.exception("[bg-collect] also failed to mark log %s as failed", refresh_log_id)


async def _mark_log_failed(db: AsyncSession, log_id: str, message: str) -> None:
    result = await db.execute(select(RefreshLog).where(RefreshLog.id == log_id))
    log = result.scalar_one_or_none()
    if log is None:
        return
    log.status = "failed"
    log.error_message = message[:2000]
    log.completed_at = datetime.now(timezone.utc)
    await db.flush()


async def has_active_refresh(
    db: AsyncSession, user_id: str, provider: str | None = None
) -> bool:
    """Check whether an in_progress refresh exists for this user.

    If `provider` is given, only refreshes for that provider count.
    """
    filters = [RefreshLog.user_id == user_id, RefreshLog.status == "in_progress"]
    if provider:
        filters.append(RefreshLog.provider == provider)
    result = await db.execute(
        select(RefreshLog.id).where(*filters).limit(1)
    )
    active = result.scalar_one_or_none() is not None
    logger.debug(
        "[has_active_refresh] user=%s provider=%s active=%s", user_id, provider, active
    )
    return active


async def get_refresh_status(
    db: AsyncSession, user_id: str, provider: str | None = None
) -> dict:
    """Return the current refresh status for the user, optionally scoped to a provider."""
    filters = [RefreshLog.user_id == user_id]
    if provider:
        filters.append(RefreshLog.provider == provider)

    result = await db.execute(
        select(RefreshLog)
        .where(*filters)
        .order_by(RefreshLog.started_at.desc())
        .limit(1)
    )
    log = result.scalar_one_or_none()
    if log is None:
        return {"status": "idle", "lastRefreshed": None}

    completed_filters = [RefreshLog.user_id == user_id, RefreshLog.status == "completed"]
    if provider:
        completed_filters.append(RefreshLog.provider == provider)

    last_completed = await db.execute(
        select(RefreshLog.completed_at)
        .where(*completed_filters)
        .order_by(RefreshLog.completed_at.desc())
        .limit(1)
    )
    last_ts = last_completed.scalar_one_or_none()

    status_dict = {
        "status": log.status,
        "lastRefreshed": last_ts.isoformat() if last_ts else None,
        "error": log.error_message if log.status == "failed" else None,
    }
    logger.debug(
        "[refresh_status] user=%s provider=%s -> %s",
        user_id, provider, status_dict["status"],
    )
    return status_dict


# ------------------------------------------------------------------
# Main collection logic
# ------------------------------------------------------------------

async def collect_and_store(
    db: AsyncSession,
    user_id: str,
    config: CloudConfiguration,
    refresh_log_id: str | None = None,
) -> RefreshLog:
    """Run a full collection cycle for one cloud configuration.

    Uses upsert (ON CONFLICT) for idempotent persistence.

    If refresh_log_id is provided, the existing (already-created) log row is
    reused so that API consumers see status=in_progress immediately on start.
    """
    provider_name = config.provider
    provider = get_provider(provider_name)
    credentials = await ensure_fresh_credentials(db, config)

    log: RefreshLog | None = None
    if refresh_log_id:
        res = await db.execute(select(RefreshLog).where(RefreshLog.id == refresh_log_id))
        log = res.scalar_one_or_none()

    if log is None:
        log = RefreshLog(
            user_id=user_id,
            configuration_id=config.id,
            provider=provider_name,
            status="in_progress",
        )
        db.add(log)
        await db.flush()

    try:
        t0 = time.monotonic()

        # --- 1. Discover all regions (background makes this safe) ---
        regions = await provider.discover_regions(credentials)
        log.regions_queried = regions
        logger.info("[collect] regions=%s", regions)

        # --- 2. Collect resources ---
        t1 = time.monotonic()
        resource_result = await provider.collect_resources(credentials, regions)
        logger.info("[collect] resources: %d found in %.1fs", len(resource_result.base_records), time.monotonic() - t1)

        resource_ids_by_region: dict[str, list[str]] = defaultdict(list)
        for rec in resource_result.base_records:
            if rec.get("state") == "running":
                resource_ids_by_region[rec["region"]].append(rec["resource_id"])

        # --- 3. Collect metrics (only for running instances) ---
        t2 = time.monotonic()
        metric_result = await provider.collect_metrics(
            credentials, dict(resource_ids_by_region), days=7
        )
        logger.info("[collect] metrics: %d found in %.1fs", len(metric_result.base_records), time.monotonic() - t2)

        # --- 4. Collect costs ---
        t3 = time.monotonic()
        cost_result = await provider.collect_costs(credentials, days=90)
        logger.info("[collect] costs: %d found in %.1fs", len(cost_result.base_records), time.monotonic() - t3)

        # --- 5. Collect alerts (only in regions with resources) ---
        t4 = time.monotonic()
        regions_with_resources = list({r["region"] for r in resource_result.base_records})
        alert_result = await provider.collect_alerts(credentials, regions_with_resources or regions[:3])
        logger.info("[collect] alerts: %d found in %.1fs", len(alert_result.base_records), time.monotonic() - t4)

        # --- 6. Upsert data ---
        t5 = time.monotonic()
        await _upsert_resources(db, user_id, config.id, resource_result)
        logger.info("[collect] upsert resources: %.1fs", time.monotonic() - t5)

        t6 = time.monotonic()
        await _upsert_costs(db, user_id, config.id, cost_result)
        logger.info("[collect] upsert costs: %.1fs", time.monotonic() - t6)

        t7 = time.monotonic()
        await _upsert_metrics(db, user_id, config.id, metric_result)
        logger.info("[collect] upsert metrics: %.1fs", time.monotonic() - t7)

        t8 = time.monotonic()
        await _upsert_alerts(db, user_id, config.id, alert_result)
        logger.info("[collect] upsert alerts: %.1fs", time.monotonic() - t8)

        # --- 7. Retention cleanup ---
        await _cleanup_old_metrics(db, user_id)
        logger.info("[collect] retention cleanup done")

        # --- 8. Finalise log ---
        log.resources_found = len(resource_result.base_records)
        log.metrics_collected = len(metric_result.base_records)
        log.cost_records = len(cost_result.base_records)
        log.alerts_found = len(alert_result.base_records)
        log.status = "completed"
        log.completed_at = datetime.now(timezone.utc)
        await db.flush()
        logger.info("[collect] TOTAL: %.1fs", time.monotonic() - t0)

    except Exception as exc:
        log.status = "failed"
        log.error_message = str(exc)[:2000]
        log.completed_at = datetime.now(timezone.utc)
        await db.flush()
        raise

    return log


# ------------------------------------------------------------------
# Upsert helpers using raw SQL ON CONFLICT
# ------------------------------------------------------------------

def _serialize_params(params: dict) -> dict:
    """Serialize dict/list values to JSON strings for JSONB columns in raw SQL."""
    out = {}
    for k, v in params.items():
        if isinstance(v, (dict, list)):
            out[k] = json.dumps(v)
        else:
            out[k] = v
    return out


async def _upsert_resources(db: AsyncSession, user_id: str, config_id, result) -> None:
    """Upsert cloud_resources + compute_resources using ON CONFLICT."""
    for base_rec, detail_rec in zip(result.base_records, result.detail_records):
        stmt = text("""
            INSERT INTO cloud_resources (id, user_id, configuration_id, provider, resource_type, resource_id, name, region, state, recorded_at)
            VALUES (gen_random_uuid(), :user_id, :config_id, :provider, :resource_type, :resource_id, :name, :region, :state, now())
            ON CONFLICT ON CONSTRAINT uq_cloud_resource
            DO UPDATE SET name = EXCLUDED.name, state = EXCLUDED.state, recorded_at = now()
            RETURNING id
        """)
        row = (await db.execute(stmt, {
            "user_id": user_id,
            "config_id": str(config_id),
            "provider": base_rec["provider"],
            "resource_type": base_rec["resource_type"],
            "resource_id": base_rec["resource_id"],
            "name": base_rec.get("name"),
            "region": base_rec["region"],
            "state": base_rec["state"],
        })).fetchone()
        resource_db_id = row[0]

        detail_rec.pop("_resource_id", None)
        cols = list(detail_rec.keys())
        col_list = ", ".join(cols)
        val_list = ", ".join(f":{c}" for c in cols)
        update_list = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols)

        detail_sql = text(f"""
            INSERT INTO compute_resources (id, cloud_resource_id, {col_list})
            VALUES (gen_random_uuid(), :cloud_resource_id, {val_list})
            ON CONFLICT (cloud_resource_id) DO UPDATE SET {update_list}
        """)
        params = _serialize_params({"cloud_resource_id": str(resource_db_id), **detail_rec})
        await db.execute(detail_sql, params)

    await db.flush()


_DETAIL_TABLE_BY_PROVIDER = {
    "cost": {"aws": "aws_cost_details", "gcp": "gcp_cost_details", "azure": "azure_cost_details"},
    "metric": {"aws": "aws_metric_details", "gcp": "gcp_metric_details", "azure": "azure_metric_details"},
    "alert": {"aws": "aws_alert_details", "gcp": "gcp_alert_details", "azure": "azure_alert_details"},
}


def _detail_table(kind: str, provider: str) -> str:
    try:
        return _DETAIL_TABLE_BY_PROVIDER[kind][provider]
    except KeyError as exc:
        raise RuntimeError(
            f"No {kind}-detail table registered for provider {provider!r}"
        ) from exc


async def _upsert_costs(db: AsyncSession, user_id: str, config_id, result) -> None:
    """Upsert cloud_costs + provider-specific cost detail using ON CONFLICT."""
    for base_rec, detail_rec in zip(result.base_records, result.detail_records):
        stmt = text("""
            INSERT INTO cloud_costs (id, user_id, configuration_id, provider, service_name, resource_type, region, amount, currency, period_date, recorded_at)
            VALUES (gen_random_uuid(), :user_id, :config_id, :provider, :service_name, :resource_type, :region, :amount, :currency, :period_date, now())
            ON CONFLICT ON CONSTRAINT uq_cloud_cost
            DO UPDATE SET amount = EXCLUDED.amount, currency = EXCLUDED.currency, resource_type = EXCLUDED.resource_type, recorded_at = now()
            RETURNING id
        """)
        row = (await db.execute(stmt, {
            "user_id": user_id,
            "config_id": str(config_id),
            "provider": base_rec["provider"],
            "service_name": base_rec["service_name"],
            "resource_type": base_rec.get("resource_type"),
            "region": base_rec.get("region"),
            "amount": base_rec["amount"],
            "currency": base_rec["currency"],
            "period_date": base_rec["period_date"],
        })).fetchone()
        cost_db_id = row[0]

        detail_rec.pop("_period_date", None)
        detail_rec.pop("_region", None)
        cols = list(detail_rec.keys())
        if not cols:
            continue
        col_list = ", ".join(cols)
        val_list = ", ".join(f":{c}" for c in cols)
        update_list = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols)
        table = _detail_table("cost", base_rec["provider"])

        detail_sql = text(f"""
            INSERT INTO {table} (id, cloud_cost_id, {col_list})
            VALUES (gen_random_uuid(), :cloud_cost_id, {val_list})
            ON CONFLICT (cloud_cost_id) DO UPDATE SET {update_list}
        """)
        params = _serialize_params({"cloud_cost_id": str(cost_db_id), **detail_rec})
        await db.execute(detail_sql, params)

    await db.flush()


async def _upsert_metrics(db: AsyncSession, user_id: str, config_id, result) -> None:
    """Insert metrics with ON CONFLICT DO NOTHING (append-only timeseries)."""
    for base_rec, detail_rec in zip(result.base_records, result.detail_records):
        stmt = text("""
            INSERT INTO cloud_metrics (id, user_id, configuration_id, provider, resource_id, resource_type, region, metric_name, metric_value, metric_unit, timestamp, recorded_at)
            VALUES (gen_random_uuid(), :user_id, :config_id, :provider, :resource_id, :resource_type, :region, :metric_name, :metric_value, :metric_unit, :timestamp, now())
            ON CONFLICT ON CONSTRAINT uq_cloud_metric DO NOTHING
            RETURNING id
        """)
        row = (await db.execute(stmt, {
            "user_id": user_id,
            "config_id": str(config_id),
            "provider": base_rec["provider"],
            "resource_id": base_rec["resource_id"],
            "resource_type": base_rec["resource_type"],
            "region": base_rec["region"],
            "metric_name": base_rec["metric_name"],
            "metric_value": base_rec["metric_value"],
            "metric_unit": base_rec["metric_unit"],
            "timestamp": base_rec["timestamp"],
        })).fetchone()

        if row is not None:
            metric_db_id = row[0]
            detail_rec.pop("_resource_id", None)
            detail_rec.pop("_timestamp", None)
            detail_rec.pop("_metric_name", None)
            cols = list(detail_rec.keys())
            if not cols:
                continue
            col_list = ", ".join(cols)
            val_list = ", ".join(f":{c}" for c in cols)
            update_list = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols)
            table = _detail_table("metric", base_rec["provider"])

            detail_sql = text(f"""
                INSERT INTO {table} (id, cloud_metric_id, {col_list})
                VALUES (gen_random_uuid(), :cloud_metric_id, {val_list})
                ON CONFLICT (cloud_metric_id) DO UPDATE SET {update_list}
            """)
            params = _serialize_params({"cloud_metric_id": str(metric_db_id), **detail_rec})
            await db.execute(detail_sql, params)

    await db.flush()


async def _upsert_alerts(db: AsyncSession, user_id: str, config_id, result) -> None:
    """Upsert cloud_alerts + aws_alert_details using ON CONFLICT."""
    for base_rec, detail_rec in zip(result.base_records, result.detail_records):
        stmt = text("""
            INSERT INTO cloud_alerts (id, user_id, configuration_id, provider, alert_id, name, state, severity, message, region, is_resolved, recorded_at)
            VALUES (gen_random_uuid(), :user_id, :config_id, :provider, :alert_id, :name, :state, :severity, :message, :region, :is_resolved, now())
            ON CONFLICT ON CONSTRAINT uq_cloud_alert
            DO UPDATE SET name = EXCLUDED.name, state = EXCLUDED.state, severity = EXCLUDED.severity,
                          message = EXCLUDED.message, is_resolved = EXCLUDED.is_resolved, recorded_at = now()
            RETURNING id
        """)
        row = (await db.execute(stmt, {
            "user_id": user_id,
            "config_id": str(config_id),
            "provider": base_rec["provider"],
            "alert_id": base_rec["alert_id"],
            "name": base_rec["name"],
            "state": base_rec["state"],
            "severity": base_rec["severity"],
            "message": base_rec.get("message"),
            "region": base_rec["region"],
            "is_resolved": base_rec["is_resolved"],
        })).fetchone()
        alert_db_id = row[0]

        detail_rec.pop("_alarm_arn", None)
        cols = list(detail_rec.keys())
        if not cols:
            continue
        col_list = ", ".join(cols)
        val_list = ", ".join(f":{c}" for c in cols)
        update_list = ", ".join(f"{c} = EXCLUDED.{c}" for c in cols)
        table = _detail_table("alert", base_rec["provider"])

        detail_sql = text(f"""
            INSERT INTO {table} (id, cloud_alert_id, {col_list})
            VALUES (gen_random_uuid(), :cloud_alert_id, {val_list})
            ON CONFLICT (cloud_alert_id) DO UPDATE SET {update_list}
        """)
        params = _serialize_params({"cloud_alert_id": str(alert_db_id), **detail_rec})
        await db.execute(detail_sql, params)

    await db.flush()


async def _cleanup_old_metrics(db: AsyncSession, user_id: str) -> None:
    """Delete metrics older than retention period."""
    cutoff = datetime.now(timezone.utc) - timedelta(days=_RETENTION_DAYS)
    await db.execute(
        delete(CloudMetric).where(
            CloudMetric.user_id == user_id,
            CloudMetric.timestamp < cutoff,
        )
    )
