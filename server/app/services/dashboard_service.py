"""
Dashboard service.

Queries the generic cloud_* tables for billing, resource, utilization, and
alert data.  Supports filtering by time range, service/resource_type, and region.
Refresh is non-blocking — it kicks off a background task and returns 202.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException, status
from sqlalchemy import DateTime, Numeric, cast, func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.cloud_alert import CloudAlert
from app.models.cloud_config import CloudConfiguration
from app.models.cloud_cost import CloudCost
from app.models.cloud_metric import CloudMetric
from app.models.cloud_resource import CloudResource
from app.models.compute_resource import ComputeResource
from app.models.refresh_log import RefreshLog

logger = logging.getLogger(__name__)

RESOURCE_TYPE_LABELS = {
    "compute": "EC2",
    "storage": "S3",
    "database": "RDS",
    "serverless": "Lambda",
}
RESOURCE_TYPE_COLORS = {
    "compute": "#FF9900",
    "storage": "#3B82F6",
    "database": "#10B981",
    "serverless": "#8B5CF6",
}

_TIME_RANGE_DAYS = {"7d": 7, "30d": 30, "90d": 90}


def _cutoff(time_range: str) -> datetime:
    days = _TIME_RANGE_DAYS.get(time_range, 30)
    return datetime.now(timezone.utc) - timedelta(days=days)


def _bucket_config(time_range: str) -> tuple[int, int]:
    days = _TIME_RANGE_DAYS.get(time_range, 30)
    if time_range == "7d":
        return 7, 1
    if time_range == "30d":
        return 4, days // 4
    return 3, days // 3


def _period_label(time_range: str, idx: int) -> str:
    if time_range == "7d":
        return ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"][idx % 7]
    if time_range == "30d":
        return f"Week {idx + 1}"
    return f"Month {idx + 1}"


def _empty_dashboard(last_refreshed: str | None = None, sync_status: str = "idle") -> dict:
    return {
        "metrics": [
            {"id": "total-resources", "title": "Total Resources", "value": "0", "change": "0 running", "changeType": "decrease", "icon": "server"},
            {"id": "monthly-cost", "title": "Monthly Cost", "value": "$0.00", "change": "0%", "changeType": "decrease", "icon": "dollar"},
            {"id": "active-alerts", "title": "Active Alerts", "value": "0", "change": "0", "changeType": "decrease", "icon": "alert"},
            {"id": "avg-utilization", "title": "Avg. Utilization", "value": "0%", "change": "0%", "changeType": "decrease", "icon": "activity"},
        ],
        "billingTrend": [],
        "costByService": [],
        "utilizationTrend": [],
        "resourceUtilization": [],
        "lastRefreshed": last_refreshed,
        "syncStatus": sync_status,
    }


# ------------------------------------------------------------------
# Main query
# ------------------------------------------------------------------

_SERVICE_TO_TYPE = {
    # AWS
    "ec2": "compute",
    "s3": "storage",
    "rds": "database",
    "lambda": "serverless",
    # GCP
    "gce": "compute",
    "gcs": "storage",
    "cloudsql": "database",
    "functions": "serverless",
    # Azure
    "vms": "compute",
    "virtual_machines": "compute",
    "blob": "storage",
    "sql": "database",
    "azure_functions": "serverless",
}


async def get_dashboard_data(
    db: AsyncSession,
    user_id: str,
    time_range: str = "30d",
    service: str = "ec2",
    region: str = "ap-south-1",
    provider: str | None = None,
) -> dict:
    import time as _time
    _t0 = _time.monotonic()
    logger.info(
        "[dashboard] GET user=%s provider=%s time_range=%s service=%s region=%s",
        user_id, provider, time_range, service, region,
    )

    # --- Config check + last refreshed ---
    cfg_filters = [
        CloudConfiguration.user_id == user_id,
        CloudConfiguration.is_active.is_(True),
    ]
    last_refreshed_filters = [
        RefreshLog.user_id == user_id,
        RefreshLog.status == "completed",
    ]
    if provider:
        cfg_filters.append(CloudConfiguration.provider == provider)
        last_refreshed_filters.append(RefreshLog.provider == provider)

    cfg_result = await db.execute(
        select(
            CloudConfiguration.id,
            select(RefreshLog.completed_at)
            .where(*last_refreshed_filters)
            .order_by(RefreshLog.completed_at.desc())
            .limit(1)
            .correlate(None)
            .scalar_subquery()
            .label("last_refreshed"),
        )
        .where(*cfg_filters)
        .limit(1)
    )
    cfg_row = cfg_result.first()

    # Check sync status (scoped to the provider being viewed)
    from app.services.collector_service import get_refresh_status
    status_info = await get_refresh_status(db, user_id, provider=provider)
    sync_status = status_info["status"]

    if cfg_row is None:
        lr_result = await db.execute(
            select(RefreshLog.completed_at)
            .where(*last_refreshed_filters)
            .order_by(RefreshLog.completed_at.desc())
            .limit(1)
        )
        lr_val = lr_result.scalar_one_or_none()
        return _empty_dashboard(lr_val.isoformat() if lr_val else None, sync_status)

    last_refreshed = cfg_row.last_refreshed.isoformat() if cfg_row.last_refreshed else None

    resource_type_filter = _SERVICE_TO_TYPE.get(service) if service != "all" else None

    cutoff = _cutoff(time_range)
    days = _TIME_RANGE_DAYS.get(time_range, 30)
    bucket_count, bucket_days = _bucket_config(time_range)
    range_start = datetime.now(timezone.utc) - timedelta(days=days)

    # ------------------------------------------------------------------
    # Query 1: Resource counts from cloud_resources
    # ------------------------------------------------------------------
    res_filters = [CloudResource.user_id == user_id]
    if provider:
        res_filters.append(CloudResource.provider == provider)
    if resource_type_filter:
        res_filters.append(CloudResource.resource_type == resource_type_filter)
    if region != "all":
        res_filters.append(CloudResource.region == region)

    res_result = await db.execute(
        select(
            func.count(CloudResource.id).label("total"),
            func.count(CloudResource.id).filter(CloudResource.state == "running").label("running"),
            func.count(CloudResource.id).filter(CloudResource.state == "stopped").label("stopped"),
        ).where(*res_filters)
    )
    res_row = res_result.one()
    total_resources = res_row.total
    total_running = res_row.running
    total_stopped = res_row.stopped

    # ------------------------------------------------------------------
    # Query 2: Monthly cost from cloud_costs
    # ------------------------------------------------------------------
    month_start = datetime.now(timezone.utc).replace(day=1).date()
    cost_filters = [CloudCost.user_id == user_id, CloudCost.period_date >= month_start]
    if provider:
        cost_filters.append(CloudCost.provider == provider)
    if resource_type_filter:
        cost_filters.append(CloudCost.resource_type == resource_type_filter)
    if region != "all":
        cost_filters.append(CloudCost.region == region)

    cost_result = await db.execute(
        select(func.coalesce(func.sum(CloudCost.amount), 0)).where(*cost_filters)
    )
    monthly_cost = float(cost_result.scalar())

    # ------------------------------------------------------------------
    # Query 3: Active alerts from cloud_alerts
    # ------------------------------------------------------------------
    alert_filters = [CloudAlert.user_id == user_id, CloudAlert.is_resolved.is_(False)]
    if provider:
        alert_filters.append(CloudAlert.provider == provider)
    if region != "all":
        alert_filters.append(CloudAlert.region == region)

    alert_result = await db.execute(
        select(func.count(CloudAlert.id)).where(*alert_filters)
    )
    total_alerts = alert_result.scalar() or 0

    # ------------------------------------------------------------------
    # Query 4: Avg CPU utilization (last 24h, running instances only)
    # ------------------------------------------------------------------
    twenty_four_h_ago = datetime.now(timezone.utc) - timedelta(hours=24)
    util_filters = [
        CloudMetric.user_id == user_id,
        CloudMetric.metric_name == "cpu_utilization",
        CloudMetric.timestamp >= twenty_four_h_ago,
    ]
    if provider:
        util_filters.append(CloudMetric.provider == provider)
    if resource_type_filter:
        util_filters.append(CloudMetric.resource_type == resource_type_filter)
    if region != "all":
        util_filters.append(CloudMetric.region == region)

    util_result = await db.execute(
        select(func.round(cast(func.avg(CloudMetric.metric_value), Numeric), 1))
        .join(
            CloudResource,
            (CloudMetric.resource_id == CloudResource.resource_id)
            & (CloudMetric.user_id == CloudResource.user_id),
        )
        .where(*util_filters, CloudResource.state == "running")
    )
    avg_cpu = float(util_result.scalar() or 0)

    # Emit real sub-stats rather than fabricated period-over-period deltas.
    # The frontend tolerates empty "change" / neutral "changeType".
    metrics = [
        {
            "id": "total-resources",
            "title": "Total Resources",
            "value": str(total_resources),
            "change": f"{total_running} running" + (f", {total_stopped} stopped" if total_stopped else ""),
            "changeType": "neutral",
            "icon": "server",
        },
        {
            "id": "monthly-cost",
            "title": "Monthly Cost",
            "value": f"${monthly_cost:,.2f}",
            "change": "this month",
            "changeType": "neutral",
            "icon": "dollar",
        },
        {
            "id": "active-alerts",
            "title": "Active Alerts",
            "value": str(total_alerts),
            "change": "unresolved" if total_alerts else "none",
            "changeType": "increase" if total_alerts else "neutral",
            "icon": "alert",
        },
        {
            "id": "avg-utilization",
            "title": "Avg. Utilization",
            "value": f"{avg_cpu}%",
            "change": "last 24h",
            "changeType": "neutral",
            "icon": "activity",
        },
    ]

    # ------------------------------------------------------------------
    # Query 5: Billing trend (line chart)
    # ------------------------------------------------------------------
    billing_bucket = func.floor(
        func.extract(
            "epoch",
            cast(CloudCost.period_date, DateTime) - cast(range_start.date(), DateTime),
        )
        / (bucket_days * 86400)
    ).label("bucket")

    bt_filters = [
        CloudCost.user_id == user_id,
        CloudCost.period_date >= range_start.date(),
    ]
    if provider:
        bt_filters.append(CloudCost.provider == provider)
    if resource_type_filter:
        bt_filters.append(CloudCost.resource_type == resource_type_filter)
    if region != "all":
        bt_filters.append(CloudCost.region == region)

    bt_result = await db.execute(
        select(billing_bucket, func.coalesce(func.sum(CloudCost.amount), 0).label("cost"))
        .where(*bt_filters)
        .group_by(text("1"))
        .order_by(text("1"))
    )
    billing_rows = {int(r.bucket): float(r.cost) for r in bt_result.all() if r.bucket is not None}
    billing_trend = [
        {"month": _period_label(time_range, i), "cost": round(billing_rows.get(i, 0), 2)}
        for i in range(bucket_count)
    ]

    # ------------------------------------------------------------------
    # Query 6: Cost by instance/machine type (pie chart)
    # ------------------------------------------------------------------
    from app.models.aws_cost_detail import AWSCostDetail
    from app.models.azure_cost_detail import AzureCostDetail
    from app.models.gcp_cost_detail import GCPCostDetail

    if provider == "gcp":
        type_col   = GCPCostDetail.machine_type
        detail_cls = GCPCostDetail
    elif provider == "azure":
        # Group by VM SKU (e.g. Standard_D4s_v5) captured in AzureCostDetail.vm_size.
        type_col   = AzureCostDetail.vm_size
        detail_cls = AzureCostDetail
    else:  # aws (default)
        type_col   = AWSCostDetail.instance_type
        detail_cls = AWSCostDetail

    cbs_filters = [
        CloudCost.user_id == user_id,
        CloudCost.period_date >= range_start.date(),
        type_col.is_not(None),
    ]
    if provider:
        cbs_filters.append(CloudCost.provider == provider)
    if region != "all":
        cbs_filters.append(CloudCost.region == region)

    cbs_stmt = (
        select(
            type_col.label("name"),
            func.sum(CloudCost.amount).label("value"),
        )
        .where(*cbs_filters)
        .group_by(type_col)
        .order_by(func.sum(CloudCost.amount).desc())
        .limit(6)
    )
    if detail_cls is not None:
        cbs_stmt = cbs_stmt.join(detail_cls, detail_cls.cloud_cost_id == CloudCost.id)

    cbs_result = await db.execute(cbs_stmt)
    # AWS orange / GCP blue / Azure blue primary colours — palette reused regardless
    instance_type_colors = ["#0078D4", "#FF9900", "#3B82F6", "#10B981", "#8B5CF6", "#F59E0B"]
    cost_by_service = [
        {"name": r.name, "value": round(float(r.value), 2), "color": instance_type_colors[i % len(instance_type_colors)]}
        for i, r in enumerate(cbs_result.all())
    ]

    # ------------------------------------------------------------------
    # Query 7: Utilization trend (bar chart) — pivot EAV metrics
    # ------------------------------------------------------------------
    ut_filters = [
        CloudMetric.user_id == user_id,
        CloudMetric.timestamp >= range_start,
        CloudMetric.metric_name.in_(["cpu_utilization", "memory_utilization", "network_in", "network_out"]),
    ]
    if provider:
        ut_filters.append(CloudMetric.provider == provider)
    if resource_type_filter:
        ut_filters.append(CloudMetric.resource_type == resource_type_filter)

    ut_bucket = func.floor(
        func.extract("epoch", CloudMetric.timestamp - range_start) / (bucket_days * 86400)
    ).label("bucket")

    ut_result = await db.execute(
        select(
            ut_bucket,
            func.round(cast(func.avg(CloudMetric.metric_value).filter(CloudMetric.metric_name == "cpu_utilization"), Numeric), 1).label("cpu"),
            func.round(cast(func.avg(CloudMetric.metric_value).filter(CloudMetric.metric_name == "memory_utilization"), Numeric), 1).label("memory"),
            func.round(cast(func.avg(CloudMetric.metric_value).filter(
                CloudMetric.metric_name.in_(["network_in", "network_out"])
            ), Numeric), 1).label("network_bytes"),
        )
        .where(*ut_filters)
        .group_by(text("1"))
        .order_by(text("1"))
    )
    ut_rows = {int(r.bucket): r for r in ut_result.all() if r.bucket is not None}

    max_net = max((float(r.network_bytes or 0) for r in ut_rows.values()), default=1) or 1
    utilization_trend = [
        {
            "day": _period_label(time_range, i),
            "cpu": round(float(ut_rows[i].cpu or 0)) if i in ut_rows else 0,
            "memory": round(float(ut_rows[i].memory or 0)) if i in ut_rows else 0,
            "network": round(float(ut_rows[i].network_bytes or 0) / max_net * 100) if i in ut_rows else 0,
        }
        for i in range(bucket_count)
    ]

    # ------------------------------------------------------------------
    # Query 8: Resource overview table (JOIN resources + compute + metrics + costs)
    # ------------------------------------------------------------------
    ro_filters = [CloudResource.user_id == user_id]
    if provider:
        ro_filters.append(CloudResource.provider == provider)
    if resource_type_filter:
        ro_filters.append(CloudResource.resource_type == resource_type_filter)
    if region != "all":
        ro_filters.append(CloudResource.region == region)

    ro_result = await db.execute(
        select(CloudResource, ComputeResource)
        .outerjoin(ComputeResource, ComputeResource.cloud_resource_id == CloudResource.id)
        .where(*ro_filters)
    )
    all_resources = ro_result.all()

    grouped: dict[str, dict] = {}
    for cr, comp in all_resources:
        key = comp.instance_type if comp else cr.resource_type
        if key not in grouped:
            grouped[key] = {"resource": key, "running": 0, "stopped": 0, "instance_ids": [], "count": 0}
        g = grouped[key]
        g["running"] += 1 if cr.state == "running" else 0
        g["stopped"] += 1 if cr.state == "stopped" else 0
        g["instance_ids"].append(cr.resource_id)
        g["count"] += 1

    resource_utilization = []
    for key, g in grouped.items():
        avg_result = await db.execute(
            select(func.round(cast(func.avg(CloudMetric.metric_value), Numeric), 0))
            .where(
                CloudMetric.user_id == user_id,
                CloudMetric.metric_name == "cpu_utilization",
                CloudMetric.resource_id.in_(g["instance_ids"]),
                CloudMetric.timestamp >= twenty_four_h_ago,
            )
        )
        avg_val = float(avg_result.scalar() or 0)

        row_cost_filters = [
            CloudCost.user_id == user_id,
            CloudCost.period_date >= month_start,
            type_col == key,
        ]
        if provider:
            row_cost_filters.append(CloudCost.provider == provider)

        row_cost_stmt = select(func.coalesce(func.sum(CloudCost.amount), 0)).where(*row_cost_filters)
        if detail_cls is not None:
            row_cost_stmt = row_cost_stmt.join(detail_cls, detail_cls.cloud_cost_id == CloudCost.id)

        cost_result2 = await db.execute(row_cost_stmt)
        type_cost = float(cost_result2.scalar())

        resource_utilization.append({
            "resource": g["resource"],
            "running": g["running"],
            "stopped": g["stopped"],
            "utilization": round(avg_val),
            "cost": f"${type_cost:,.2f}",
        })

    logger.info(
        "[dashboard] GET completed in %.1fms  resources=%d sync=%s",
        (_time.monotonic() - _t0) * 1000, total_resources, sync_status,
    )

    return {
        "metrics": metrics,
        "billingTrend": billing_trend,
        "costByService": cost_by_service,
        "utilizationTrend": utilization_trend,
        "resourceUtilization": resource_utilization,
        "lastRefreshed": last_refreshed,
        "syncStatus": sync_status,
    }


# ------------------------------------------------------------------
# Refresh endpoint logic (non-blocking)
# ------------------------------------------------------------------

async def start_refresh(
    db: AsyncSession, user_id: str, provider: str | None = None
) -> dict:
    """Validate config and check for active refresh. Returns config info for background dispatch.

    If `provider` is given, the refresh targets that specific provider's
    CloudConfiguration. Otherwise the user's first active config is chosen
    (back-compat behaviour).
    """
    from app.services.collector_service import has_active_refresh
    logger.info("[refresh] start_refresh called for user=%s provider=%s", user_id, provider)

    filters = [
        CloudConfiguration.user_id == user_id,
        CloudConfiguration.is_active.is_(True),
    ]
    if provider:
        filters.append(CloudConfiguration.provider == provider)

    result = await db.execute(
        select(CloudConfiguration).where(*filters).limit(1)
    )
    config = result.scalar_one_or_none()

    if config is None:
        detail = (
            f"No active {provider.upper()} configuration found. Please configure it first."
            if provider else "Please configure a cloud provider first"
        )
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=detail,
        )

    if await has_active_refresh(db, user_id, provider=config.provider):
        logger.info(
            "[refresh] already_running for user=%s provider=%s", user_id, config.provider
        )
        return {"status": "already_running", "message": "A refresh is already in progress"}

    logger.info(
        "[refresh] accepted — dispatching background collection for config=%s provider=%s",
        config.id, config.provider,
    )
    return {
        "status": "accepted",
        "config_id": str(config.id),
        "user_id": user_id,
        "provider": config.provider,
    }
