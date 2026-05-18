"""GCP provider — collects Compute Engine resources, estimated costs,
Cloud Monitoring metrics, and alert policies via the google-cloud-* SDKs.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from google.cloud import compute_v1, monitoring_v3
from google.oauth2 import service_account

from app.providers.base import CloudProvider, CollectionResult

logger = logging.getLogger(__name__)

_METRIC_ALIGN_SECONDS = 3600  # 1-hour points to match AWS provider

# Built-in hourly USD rate table for common machine types (us-central1-ish list
# price, linux, on-demand). Costs collected by this provider are ESTIMATES —
# Google Cloud does not expose daily cost time-series without BigQuery export.
_MACHINE_TYPE_HOURLY_USD: dict[str, float] = {
    # E2 shared-core
    "e2-micro": 0.00838,
    "e2-small": 0.01675,
    "e2-medium": 0.03351,
    # E2 standard
    "e2-standard-2": 0.06701,
    "e2-standard-4": 0.13402,
    "e2-standard-8": 0.26805,
    "e2-standard-16": 0.53611,
    "e2-standard-32": 1.07221,
    # E2 highcpu
    "e2-highcpu-2": 0.04948,
    "e2-highcpu-4": 0.09896,
    "e2-highcpu-8": 0.19793,
    # E2 highmem
    "e2-highmem-2": 0.09039,
    "e2-highmem-4": 0.18078,
    "e2-highmem-8": 0.36156,
    # N1 standard
    "n1-standard-1": 0.0475,
    "n1-standard-2": 0.0950,
    "n1-standard-4": 0.1900,
    "n1-standard-8": 0.3800,
    "n1-standard-16": 0.7600,
    "n1-standard-32": 1.5200,
    # N2 standard
    "n2-standard-2": 0.0971,
    "n2-standard-4": 0.1941,
    "n2-standard-8": 0.3882,
    "n2-standard-16": 0.7765,
    # C2 standard
    "c2-standard-4": 0.2088,
    "c2-standard-8": 0.4176,
    "c2-standard-16": 0.8352,
    # N2D standard
    "n2d-standard-2": 0.08452,
    "n2d-standard-4": 0.16904,
    "n2d-standard-8": 0.33808,
    # F1-micro legacy
    "f1-micro": 0.0076,
    "g1-small": 0.0257,
}

# GCP alert policies are global; we record them with region="global".
_ALERT_REGION = "global"


def _sa_info(credentials: dict) -> dict:
    """Extract the service-account dict from our stored credentials payload.

    Accepts either the raw SA dict or our wrapper {"serviceAccountJson": ...}.
    Handles a JSON-string inner value so we only decode once per call.
    """
    if "serviceAccountJson" in credentials:
        sa = credentials["serviceAccountJson"]
        if isinstance(sa, str):
            sa = json.loads(sa)
        return sa
    return credentials


def _creds_and_project(credentials: dict) -> tuple[service_account.Credentials, str]:
    """Build google.auth creds and pick the project ID in a single JSON parse."""
    sa = _sa_info(credentials)
    creds = service_account.Credentials.from_service_account_info(
        sa, scopes=["https://www.googleapis.com/auth/cloud-platform"]
    )
    return creds, sa["project_id"]


def _normalise_state(gcp_status: str) -> str:
    """Map GCE status values to the AWS-style state strings the UI expects."""
    s = (gcp_status or "").upper()
    if s == "RUNNING":
        return "running"
    if s in {"TERMINATED", "STOPPED", "STOPPING", "SUSPENDED", "SUSPENDING"}:
        return "stopped"
    if s in {"PROVISIONING", "STAGING", "REPAIRING"}:
        return "pending"
    return s.lower() or "unknown"


def _region_from_zone(zone: str) -> str:
    """'zones/us-central1-a' or 'us-central1-a' -> 'us-central1'."""
    if "/" in zone:
        zone = zone.rsplit("/", 1)[-1]
    parts = zone.rsplit("-", 1)
    return parts[0] if len(parts) == 2 and parts[1].isalpha() and len(parts[1]) == 1 else zone


def _machine_type_short(machine_type_url: str | None) -> str | None:
    if not machine_type_url:
        return None
    return machine_type_url.rsplit("/", 1)[-1]


def _hourly_rate(machine_type: str | None) -> float:
    if not machine_type:
        return 0.0
    return _MACHINE_TYPE_HOURLY_USD.get(machine_type, 0.0)


class GCPProvider(CloudProvider):
    """Collects Compute Engine data from GCP using the google-cloud-* SDKs."""

    # ------------------------------------------------------------------
    # discover_regions
    # ------------------------------------------------------------------

    async def discover_regions(self, credentials: dict) -> list[str]:
        def _fetch() -> list[str]:
            creds, project = _creds_and_project(credentials)
            client = compute_v1.RegionsClient(credentials=creds)
            req = compute_v1.ListRegionsRequest(project=project)
            out: list[str] = []
            for r in client.list(request=req):
                status = (r.status or "").upper()
                if status in {"UP", ""}:
                    out.append(r.name)
            return out

        return await asyncio.to_thread(_fetch)

    # ------------------------------------------------------------------
    # collect_resources (aggregatedList — one call, all zones)
    # ------------------------------------------------------------------

    async def collect_resources(
        self, credentials: dict, regions: list[str] | None = None
    ) -> CollectionResult:
        def _fetch() -> tuple[list[dict], list[dict]]:
            creds, project = _creds_and_project(credentials)
            client = compute_v1.InstancesClient(credentials=creds)
            req = compute_v1.AggregatedListInstancesRequest(
                project=project, max_results=500
            )

            base, detail = [], []
            for zone_key, scoped in client.aggregated_list(request=req):
                instances = getattr(scoped, "instances", None) or []
                if not instances:
                    continue
                region = _region_from_zone(zone_key)
                if regions and region not in regions:
                    continue
                zone_short = zone_key.rsplit("/", 1)[-1]

                for inst in instances:
                    machine_type = _machine_type_short(inst.machine_type)
                    net_ifaces = list(inst.network_interfaces or [])
                    primary_nic = net_ifaces[0] if net_ifaces else None
                    public_ip = None
                    if primary_nic and primary_nic.access_configs:
                        public_ip = primary_nic.access_configs[0].nat_i_p or None
                    private_ip = primary_nic.network_i_p if primary_nic else None

                    labels = dict(inst.labels) if inst.labels else None
                    disks = [
                        {
                            "boot": bool(d.boot),
                            "source": d.source,
                            "deviceName": d.device_name,
                        }
                        for d in (inst.disks or [])
                    ]

                    base.append({
                        "provider": "gcp",
                        "resource_type": "compute",
                        "resource_id": str(inst.id),
                        "name": inst.name,
                        "region": region,
                        "state": _normalise_state(inst.status),
                    })
                    detail.append({
                        "_resource_id": str(inst.id),
                        "instance_type": machine_type or "unknown",
                        "availability_zone": zone_short,
                        "launch_time": _parse_rfc3339(inst.creation_timestamp),
                        "platform": "linux",
                        "vpc_id": (
                            primary_nic.network.rsplit("/", 1)[-1]
                            if primary_nic and primary_nic.network
                            else None
                        ),
                        "subnet_id": (
                            primary_nic.subnetwork.rsplit("/", 1)[-1]
                            if primary_nic and primary_nic.subnetwork
                            else None
                        ),
                        "public_ip": public_ip,
                        "private_ip": private_ip,
                        "image_id": None,
                        "key_name": None,
                        "tags": labels,
                        "properties": {"disks": disks, "self_link": inst.self_link},
                    })

            return base, detail

        base, detail = await asyncio.to_thread(_fetch)
        return CollectionResult(base_records=base, detail_records=detail)

    # ------------------------------------------------------------------
    # collect_metrics — Cloud Monitoring time series
    # ------------------------------------------------------------------

    async def collect_metrics(
        self,
        credentials: dict,
        resource_ids_by_region: dict[str, list[str]],
        days: int = 7,
    ) -> CollectionResult:
        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(days=days)

        all_ids: list[str] = []
        for ids in resource_ids_by_region.values():
            all_ids.extend(ids)
        if not all_ids:
            return CollectionResult(base_records=[], detail_records=[])

        # Map instance_id -> region so we can tag metrics correctly even though
        # Cloud Monitoring returns them in a single response.
        id_to_region: dict[str, str] = {}
        for region, ids in resource_ids_by_region.items():
            for iid in ids:
                id_to_region[iid] = region

        metric_defs = [
            # (our_name, gcp_metric_type, unit, aligner, scale_fn)
            ("cpu_utilization", "compute.googleapis.com/instance/cpu/utilization",
             "percent", monitoring_v3.Aggregation.Aligner.ALIGN_MEAN, lambda v: v * 100.0),
            ("network_in", "compute.googleapis.com/instance/network/received_bytes_count",
             "bytes", monitoring_v3.Aggregation.Aligner.ALIGN_SUM, lambda v: v),
            ("network_out", "compute.googleapis.com/instance/network/sent_bytes_count",
             "bytes", monitoring_v3.Aggregation.Aligner.ALIGN_SUM, lambda v: v),
            # agent metric — only present if Ops Agent is installed; failures are swallowed
            ("memory_utilization", "agent.googleapis.com/memory/percent_used",
             "percent", monitoring_v3.Aggregation.Aligner.ALIGN_MEAN, lambda v: v),
        ]

        def _fetch() -> tuple[list[dict], list[dict]]:
            creds, project = _creds_and_project(credentials)
            client = monitoring_v3.MetricServiceClient(credentials=creds)
            project_name = f"projects/{project}"

            interval = monitoring_v3.TimeInterval(
                start_time=start_time, end_time=end_time
            )

            base: list[dict] = []
            detail: list[dict] = []

            for metric_name, metric_type, unit, aligner, scale_fn in metric_defs:
                aggregation = monitoring_v3.Aggregation(
                    alignment_period={"seconds": _METRIC_ALIGN_SECONDS},
                    per_series_aligner=aligner,
                )
                # GCE instance monitored resource uses `resource.labels.instance_id`.
                # agent.googleapis.com/* metrics use `gce_instance` too.
                filt = f'metric.type = "{metric_type}"'

                try:
                    results = client.list_time_series(
                        request={
                            "name": project_name,
                            "filter": filt,
                            "interval": interval,
                            "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
                            "aggregation": aggregation,
                        }
                    )
                except Exception as exc:
                    logger.warning(
                        "[gcp-metrics] list_time_series failed for %s: %s", metric_type, exc
                    )
                    continue

                for ts in results:
                    labels = dict(ts.resource.labels) if ts.resource.labels else {}
                    iid = labels.get("instance_id")
                    if not iid or iid not in id_to_region:
                        continue
                    region = id_to_region[iid]

                    for point in ts.points:
                        val = point.value.double_value
                        if val == 0.0 and point.value.int64_value:
                            val = float(point.value.int64_value)
                        scaled = scale_fn(val)
                        # proto-plus exposes the end_time as a datetime already;
                        # normalise to UTC-aware.
                        raw_time = point.interval.end_time
                        point_time = (
                            raw_time.replace(tzinfo=timezone.utc)
                            if raw_time.tzinfo is None
                            else raw_time.astimezone(timezone.utc)
                        )

                        base.append({
                            "provider": "gcp",
                            "resource_id": iid,
                            "resource_type": "compute",
                            "region": region,
                            "metric_name": metric_name,
                            "metric_value": float(scaled),
                            "metric_unit": unit,
                            "timestamp": point_time,
                        })
                        detail.append({
                            "_resource_id": iid,
                            "_timestamp": point_time,
                            "_metric_name": metric_name,
                            "metric_type": metric_type,
                            "resource_labels": labels,
                            "period": _METRIC_ALIGN_SECONDS,
                            "aligner": monitoring_v3.Aggregation.Aligner(aligner).name,
                        })

            return base, detail

        base, detail = await asyncio.to_thread(_fetch)
        return CollectionResult(base_records=base, detail_records=detail)

    # ------------------------------------------------------------------
    # collect_costs — estimated from running inventory × hourly SKU rates
    # ------------------------------------------------------------------

    async def collect_costs(self, credentials: dict, days: int = 90) -> CollectionResult:
        # Pull the running VM inventory, bucketed by (region, machine_type, zone),
        # then generate one daily synthetic cost row per day for the requested
        # window. This matches the AWS Cost Explorer shape well enough for the
        # dashboard without requiring BigQuery billing export.
        def _fetch_inventory() -> list[dict]:
            creds, project = _creds_and_project(credentials)
            client = compute_v1.InstancesClient(credentials=creds)
            req = compute_v1.AggregatedListInstancesRequest(project=project, max_results=500)

            out: list[dict] = []
            for zone_key, scoped in client.aggregated_list(request=req):
                instances = getattr(scoped, "instances", None) or []
                for inst in instances:
                    if (inst.status or "").upper() != "RUNNING":
                        continue
                    mt = _machine_type_short(inst.machine_type)
                    region = _region_from_zone(zone_key)
                    zone_short = zone_key.rsplit("/", 1)[-1]
                    out.append({
                        "region": region,
                        "zone": zone_short,
                        "machine_type": mt,
                        "hourly": _hourly_rate(mt),
                    })
            return out

        inventory = await asyncio.to_thread(_fetch_inventory)

        # Aggregate per (region, machine_type): sum of hourly rates × 24 = daily cost
        buckets: dict[tuple[str, str, str], float] = {}
        for row in inventory:
            key = (row["region"], row["machine_type"] or "unknown", row["zone"])
            buckets[key] = buckets.get(key, 0.0) + row["hourly"] * 24.0

        end_date = date.today()
        start_date = end_date - timedelta(days=days)

        base: list[dict] = []
        detail: list[dict] = []
        cur = start_date
        while cur < end_date:
            for (region, mt, zone), daily in buckets.items():
                if daily == 0.0:
                    continue
                base.append({
                    "provider": "gcp",
                    "service_name": "Compute Engine",
                    "resource_type": "compute",
                    "region": region,
                    "amount": Decimal(f"{daily:.4f}"),
                    "currency": "USD",
                    "period_date": cur,
                })
                detail.append({
                    "_period_date": cur,
                    "_region": region,
                    "machine_type": mt,
                    "sku_description": f"{mt} on-demand (estimated)",
                    "zone": zone,
                    "is_estimated": True,
                })
            cur += timedelta(days=1)

        return CollectionResult(base_records=base, detail_records=detail)

    # ------------------------------------------------------------------
    # collect_alerts — Cloud Monitoring alert policies
    # ------------------------------------------------------------------

    async def collect_alerts(self, credentials: dict, regions: list[str]) -> CollectionResult:
        def _fetch() -> tuple[list[dict], list[dict]]:
            creds, project = _creds_and_project(credentials)
            client = monitoring_v3.AlertPolicyServiceClient(credentials=creds)
            project_name = f"projects/{project}"

            base: list[dict] = []
            detail: list[dict] = []
            try:
                policies = client.list_alert_policies(name=project_name)
            except Exception as exc:
                logger.warning("[gcp-alerts] list_alert_policies failed: %s", exc)
                return base, detail

            for p in policies:
                # proto-plus exposes `enabled` as a plain Python bool
                # (default False), not a google.protobuf.BoolValue wrapper.
                enabled = bool(p.enabled)
                state = "alarm" if enabled else "ok"
                severity = "warning" if enabled else "info"

                conditions_json = []
                for c in p.conditions or []:
                    conditions_json.append({
                        "displayName": c.display_name,
                        "name": c.name,
                    })

                documentation = (
                    p.documentation.content if p.documentation and p.documentation.content else None
                )
                # `combiner` is always an enum instance (UNSPECIFIED=0 by default).
                combiner_name = p.combiner.name if p.combiner is not None else None

                base.append({
                    "provider": "gcp",
                    "alert_id": p.name,
                    "name": p.display_name or p.name.rsplit("/", 1)[-1],
                    "state": state,
                    "severity": severity,
                    "message": documentation,
                    "region": _ALERT_REGION,
                    "is_resolved": not enabled,
                })
                detail.append({
                    "_alarm_arn": p.name,
                    "policy_name": p.name,
                    "enabled": enabled,
                    "combiner": combiner_name,
                    "conditions": conditions_json,
                    "documentation": documentation,
                })

            return base, detail

        base, detail = await asyncio.to_thread(_fetch)
        return CollectionResult(base_records=base, detail_records=detail)


def _parse_rfc3339(s: str | None) -> datetime | None:
    """Safely parse RFC-3339 timestamps returned by the Compute API."""
    if not s:
        return None
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00"))
    except ValueError:
        return None
