"""Azure provider — collects Virtual Machine resources, Cost Management costs,
Azure Monitor metrics, and metric-alert rules via the azure-mgmt-* SDKs.

Authentication
--------------
Uses a Service Principal passed in the decrypted credentials dict:
    {
        "tenantId":        "<tenant GUID>",
        "clientId":        "<app registration GUID>",
        "clientSecret":    "<secret value>",
        # Optional at config time — auto-discovered at save_config time:
        "subscriptionIds": ["<sub-1>", "<sub-2>", ...],
        # Back-compat: a single subscriptionId string is also accepted.
        "subscriptionId":  "<sub-guid>",
    }

When the user leaves subscriptionId blank the config service enumerates every
subscription the SP can read via SubscriptionClient and stores the list in
`subscriptionIds`. This provider then iterates over each subscription during
collection, in parallel, so one SP can cover an entire tenant.
"""

from __future__ import annotations

import asyncio
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any

from app.providers.base import CloudProvider, CollectionResult

logger = logging.getLogger(__name__)

# Number of parallel worker threads used to fan out across subscriptions and
# per-VM metric calls. Kept small so we stay well under Azure's per-tenant
# throttling (SubscriptionRequestsPerMinute = 12000 by default, VM reads ~1200/min).
_MAX_WORKERS = 8

# Metric aggregation window (seconds) — one hour matches the AWS/GCP providers
# and keeps per-VM query cost low (168 points for a 7-day window).
_METRIC_PERIOD_SECONDS = 3600
_METRIC_INTERVAL = "PT1H"

# Alerts in Azure are subscription-scoped rules, not regional. Mirrors how the
# GCP provider records alert_policies with region="global".
_ALERT_REGION = "global"


# ------------------------------------------------------------------
# Credential helpers
# ------------------------------------------------------------------

def _build_credential(credentials: dict[str, Any]):
    """Return a ClientSecretCredential built from the stored SP secret."""
    # Lazy imports keep the backend importable when the Azure SDK isn't present
    # (for AWS/GCP-only deployments).
    from azure.identity import ClientSecretCredential

    return ClientSecretCredential(
        tenant_id=credentials["tenantId"],
        client_id=credentials["clientId"],
        client_secret=credentials["clientSecret"],
    )


def _subscription_ids(credentials: dict[str, Any]) -> list[str]:
    """Return the list of subscription IDs to iterate over for this SP.

    Preference order:
      1. `subscriptionIds` — pre-discovered list stored at save time.
      2. `subscriptionId` — single sub provided by the user.
      3. Empty list — caller should log and skip collection.
    """
    ids = credentials.get("subscriptionIds")
    if isinstance(ids, list) and ids:
        return [str(s) for s in ids]
    single = credentials.get("subscriptionId")
    if single:
        return [str(single)]
    return []


def _normalise_power_state(power_state: str | None) -> str:
    """Map Azure VM power states to the AWS/GCP-style values the dashboard expects.

    Azure reports VM power state as strings like 'PowerState/running',
    'PowerState/deallocated', 'PowerState/stopped', 'PowerState/starting'.
    """
    if not power_state:
        return "unknown"
    token = power_state.split("/")[-1].lower()
    if token == "running":
        return "running"
    if token in {"deallocated", "stopped", "deallocating", "stopping"}:
        return "stopped"
    if token in {"starting", "provisioning"}:
        return "pending"
    return token or "unknown"


def _power_state_from_instance_view(instance_view) -> str | None:
    """Pluck 'PowerState/xxx' out of an Azure InstanceView statuses list."""
    statuses = getattr(instance_view, "statuses", None) or []
    for s in statuses:
        code = getattr(s, "code", None) or ""
        if code.startswith("PowerState/"):
            return code
    return None


def _severity_label(severity: int | None) -> str:
    """Azure alert rules expose severity 0-4. Map to the UI's label space."""
    mapping = {0: "critical", 1: "critical", 2: "warning", 3: "info", 4: "info"}
    return mapping.get(severity, "info") if severity is not None else "info"


# ------------------------------------------------------------------
# Provider
# ------------------------------------------------------------------

class AzureProvider(CloudProvider):
    """Collects Azure Compute + Monitor + Cost Management data for one SP.

    Every `collect_*` method iterates across every subscription the SP has
    access to and returns a CollectionResult shaped for collector_service's
    upsert helpers.
    """

    # ------------------------------------------------------------------
    # discover_regions
    # ------------------------------------------------------------------

    async def discover_regions(self, credentials: dict) -> list[str]:
        sub_ids = _subscription_ids(credentials)
        if not sub_ids:
            logger.warning("[azure] discover_regions: no subscription IDs available")
            return []

        def _fetch() -> list[str]:
            from azure.mgmt.subscription import SubscriptionClient

            cred = _build_credential(credentials)
            sub_client = SubscriptionClient(cred)
            seen: set[str] = set()

            for sub_id in sub_ids:
                try:
                    for loc in sub_client.subscriptions.list_locations(sub_id):
                        if getattr(loc, "name", None):
                            seen.add(loc.name)
                except Exception as exc:
                    # One bad subscription shouldn't kill discovery for the others.
                    logger.warning(
                        "[azure] list_locations failed for subscription %s: %s",
                        sub_id, exc,
                    )
            return sorted(seen)

        return await asyncio.to_thread(_fetch)

    # ------------------------------------------------------------------
    # collect_resources
    # ------------------------------------------------------------------

    async def collect_resources(
        self, credentials: dict, regions: list[str] | None = None
    ) -> CollectionResult:
        sub_ids = _subscription_ids(credentials)
        if not sub_ids:
            logger.warning("[azure] collect_resources: no subscriptions, skipping")
            return CollectionResult(base_records=[], detail_records=[])

        def _fetch_one(sub_id: str) -> tuple[list[dict], list[dict]]:
            from azure.mgmt.compute import ComputeManagementClient

            cred = _build_credential(credentials)
            compute = ComputeManagementClient(cred, sub_id)

            base: list[dict] = []
            detail: list[dict] = []

            try:
                vms = list(compute.virtual_machines.list_all())
            except Exception as exc:
                logger.warning(
                    "[azure] virtual_machines.list_all failed for sub %s: %s",
                    sub_id, exc,
                )
                return base, detail

            for vm in vms:
                region = (vm.location or "").lower()
                if regions and region not in regions:
                    continue

                rg = _resource_group_from_arm_id(vm.id)
                power_state = None
                if rg and vm.name:
                    try:
                        iv = compute.virtual_machines.instance_view(rg, vm.name)
                        power_state = _power_state_from_instance_view(iv)
                    except Exception as exc:
                        logger.debug(
                            "[azure] instance_view failed vm=%s rg=%s: %s",
                            vm.name, rg, exc,
                        )
                state = _normalise_power_state(power_state)

                # vm_id is a stable GUID that fits in cloud_resources.resource_id (VARCHAR(100))
                # unlike the full ARM resource ID which can exceed 250 chars. Skip any
                # VM that somehow returns no GUID — the full ARM ID would overflow the
                # column and blow up the whole collection.
                vm_guid = getattr(vm, "vm_id", None)
                if not vm_guid:
                    logger.warning(
                        "[azure] VM %s in sub=%s has no vm_id — skipping", vm.id, sub_id,
                    )
                    continue
                os_type = None
                os_profile = getattr(vm, "os_profile", None)
                storage_profile = getattr(vm, "storage_profile", None)
                if storage_profile and getattr(storage_profile, "os_disk", None):
                    os_type = getattr(storage_profile.os_disk, "os_type", None)
                    os_type = str(os_type).lower() if os_type else None

                vm_size = (
                    getattr(vm.hardware_profile, "vm_size", None)
                    if getattr(vm, "hardware_profile", None)
                    else None
                )

                tags = dict(vm.tags) if getattr(vm, "tags", None) else None

                base.append({
                    "provider": "azure",
                    "resource_type": "compute",
                    "resource_id": vm_guid,
                    "name": vm.name,
                    "region": region,
                    "state": state,
                })
                detail.append({
                    "_resource_id": vm_guid,
                    "instance_type": vm_size or "unknown",
                    "availability_zone": (vm.zones[0] if getattr(vm, "zones", None) else region),
                    "platform": os_type or "linux",
                    "launch_time": _parse_datetime(getattr(vm, "time_created", None)),
                    "vpc_id": None,
                    "subnet_id": None,
                    "public_ip": None,
                    "private_ip": None,
                    "image_id": _image_reference_id(vm),
                    "key_name": None,
                    "tags": tags,
                    "properties": {
                        "arm_id": vm.id,
                        "subscription_id": sub_id,
                        "resource_group": rg,
                        "os_profile": os_profile.computer_name if os_profile else None,
                    },
                })

            logger.info(
                "[azure] collect_resources sub=%s: %d VM(s)", sub_id, len(base)
            )
            return base, detail

        base_all, detail_all = await _fan_out(sub_ids, _fetch_one)
        return CollectionResult(base_records=base_all, detail_records=detail_all)

    # ------------------------------------------------------------------
    # collect_costs — Cost Management Query API (actual daily costs)
    # ------------------------------------------------------------------

    async def collect_costs(self, credentials: dict, days: int = 90) -> CollectionResult:
        sub_ids = _subscription_ids(credentials)
        if not sub_ids:
            return CollectionResult(base_records=[], detail_records=[])

        end_date = datetime.now(timezone.utc).date()
        start_date = end_date - timedelta(days=days)

        def _fetch_one(sub_id: str) -> tuple[list[dict], list[dict]]:
            from azure.mgmt.costmanagement import CostManagementClient
            from azure.mgmt.costmanagement.models import (
                QueryAggregation,
                QueryComparisonExpression,
                QueryDataset,
                QueryDatasetConfiguration,
                QueryDefinition,
                QueryFilter,
                QueryGrouping,
                QueryTimePeriod,
                TimeframeType,
            )

            cred = _build_credential(credentials)
            client = CostManagementClient(cred)
            scope = f"/subscriptions/{sub_id}"

            query = QueryDefinition(
                type="ActualCost",
                timeframe=TimeframeType.CUSTOM,
                time_period=QueryTimePeriod(
                    from_property=datetime.combine(start_date, datetime.min.time(), tzinfo=timezone.utc),
                    to=datetime.combine(end_date, datetime.max.time(), tzinfo=timezone.utc),
                ),
                dataset=QueryDataset(
                    granularity="Daily",
                    configuration=QueryDatasetConfiguration(columns=["Cost"]),
                    aggregation={"totalCost": QueryAggregation(name="Cost", function="Sum")},
                    grouping=[
                        QueryGrouping(type="Dimension", name="ResourceLocation"),
                        QueryGrouping(type="Dimension", name="MeterSubCategory"),
                        QueryGrouping(type="Dimension", name="MeterName"),
                        QueryGrouping(type="Dimension", name="ResourceGroup"),
                    ],
                    # Scope to compute-related cost records only; avoids pulling
                    # the full cost ledger which can be huge for a production sub.
                    filter=QueryFilter(
                        dimensions=QueryComparisonExpression(
                            name="MeterCategory",
                            operator="In",
                            values=["Virtual Machines"],
                        )
                    ),
                ),
            )

            base: list[dict] = []
            detail: list[dict] = []
            try:
                result = client.query.usage(scope=scope, parameters=query)
            except Exception as exc:
                logger.warning(
                    "[azure] cost query failed for sub %s: %s", sub_id, exc
                )
                return base, detail

            columns = [c.name for c in (result.columns or [])]
            # Robust against column reordering between API versions.
            def _idx(name: str) -> int:
                try:
                    return columns.index(name)
                except ValueError:
                    return -1

            i_cost    = _idx("PreTaxCost") if _idx("PreTaxCost") >= 0 else _idx("Cost")
            i_date    = _idx("UsageDate")
            i_loc     = _idx("ResourceLocation")
            i_sub     = _idx("MeterSubCategory")
            i_meter   = _idx("MeterName")
            i_rg      = _idx("ResourceGroup")
            i_curr    = _idx("Currency")

            for row in (result.rows or []):
                amount = float(row[i_cost]) if i_cost >= 0 else 0.0
                if amount <= 0:
                    continue

                # UsageDate comes back as an integer yyyymmdd or as a date string.
                period = _parse_cost_date(row[i_date]) if i_date >= 0 else end_date
                region = (row[i_loc] or "").lower() if i_loc >= 0 else None
                meter_name = row[i_meter] if i_meter >= 0 else None
                meter_sub = row[i_sub] if i_sub >= 0 else None
                rg = row[i_rg] if i_rg >= 0 else None
                currency = (row[i_curr] if i_curr >= 0 else None) or "USD"

                base.append({
                    "provider":      "azure",
                    "service_name":  "Virtual Machines",
                    "resource_type": "compute",
                    "region":        region,
                    "amount":        Decimal(f"{amount:.4f}"),
                    "currency":      currency,
                    "period_date":   period,
                })
                detail.append({
                    "_period_date":      period,
                    "_region":           region,
                    "vm_size":           meter_name,
                    "meter_category":    "Virtual Machines",
                    "meter_subcategory": meter_sub,
                    "subscription_id":   sub_id,
                    "resource_group":    rg,
                })

            logger.info(
                "[azure] collect_costs sub=%s: %d rows", sub_id, len(base)
            )
            return base, detail

        base_all, detail_all = await _fan_out(sub_ids, _fetch_one)
        return CollectionResult(base_records=base_all, detail_records=detail_all)

    # ------------------------------------------------------------------
    # collect_metrics — Azure Monitor platform + guest metrics
    # ------------------------------------------------------------------

    async def collect_metrics(
        self,
        credentials: dict,
        resource_ids_by_region: dict[str, list[str]],
        days: int = 7,
    ) -> CollectionResult:
        sub_ids = _subscription_ids(credentials)
        if not sub_ids:
            return CollectionResult(base_records=[], detail_records=[])

        # The collector passes us vm_id GUIDs; Azure Monitor needs the full ARM
        # resource ID. Re-list the VMs once per subscription to rebuild that
        # mapping. Cheaper than growing cloud_resources.resource_id to 500
        # chars and breaking the existing schema.
        wanted_ids: set[str] = {
            vid for ids in resource_ids_by_region.values() for vid in ids
        }
        if not wanted_ids:
            return CollectionResult(base_records=[], detail_records=[])

        end_time = datetime.now(timezone.utc)
        start_time = end_time - timedelta(days=days)
        timespan = f"{start_time.isoformat()}/{end_time.isoformat()}"

        # (our_name, metric_name_on_api, namespace, unit, aggregation, scale)
        platform_metrics = [
            ("cpu_utilization", "Percentage CPU",    "Microsoft.Compute/virtualMachines", "percent", "Average", lambda v: v),
            ("network_in",      "Network In Total",  "Microsoft.Compute/virtualMachines", "bytes",   "Total",   lambda v: v),
            ("network_out",     "Network Out Total", "Microsoft.Compute/virtualMachines", "bytes",   "Total",   lambda v: v),
        ]
        # Best-effort — present only if the Azure Monitor Agent / legacy
        # diagnostics extension is installed on the VM. Failures are logged at
        # DEBUG and the VM simply has no memory samples for that window.
        guest_memory_metrics = [
            ("memory_utilization", "Available Memory Bytes", "azure.vm.linux.guestmetrics",   "bytes", "Average"),
            ("memory_utilization", "Available Memory Bytes", "azure.vm.windows.guestmetrics", "bytes", "Average"),
        ]

        def _fetch_one(sub_id: str) -> tuple[list[dict], list[dict]]:
            from azure.mgmt.compute import ComputeManagementClient
            from azure.mgmt.monitor import MonitorManagementClient

            cred = _build_credential(credentials)
            compute = ComputeManagementClient(cred, sub_id)
            monitor = MonitorManagementClient(cred, sub_id)

            # Build vm_id (GUID) -> (arm_id, region) map.
            vm_map: dict[str, tuple[str, str]] = {}
            try:
                for vm in compute.virtual_machines.list_all():
                    vid = getattr(vm, "vm_id", None)
                    if vid and vid in wanted_ids:
                        vm_map[vid] = (vm.id, (vm.location or "").lower())
            except Exception as exc:
                logger.warning(
                    "[azure] list_all (for metric arm-id map) failed sub=%s: %s",
                    sub_id, exc,
                )
                return [], []

            if not vm_map:
                return [], []

            base: list[dict] = []
            detail: list[dict] = []

            for vm_guid, (arm_id, region) in vm_map.items():
                # Platform metrics — one call returning three series.
                names = ",".join(m[1] for m in platform_metrics)
                aggs  = ",".join({m[4] for m in platform_metrics})
                try:
                    platform_resp = monitor.metrics.list(
                        resource_uri=arm_id,
                        timespan=timespan,
                        interval=_METRIC_INTERVAL,
                        metricnames=names,
                        aggregation=aggs,
                    )
                except Exception as exc:
                    logger.warning(
                        "[azure] platform metrics.list failed vm=%s: %s", vm_guid, exc
                    )
                    platform_resp = None

                if platform_resp and platform_resp.value:
                    # Azure Monitor's doc does not guarantee response ordering
                    # matches `metricnames`. Match each returned Metric to its
                    # config by the API metric name.
                    cfg_by_api_name = {cfg[1]: cfg for cfg in platform_metrics}
                    for series in platform_resp.value:
                        api_name = getattr(getattr(series, "name", None), "value", None) \
                                   or getattr(series, "name", None)
                        cfg = cfg_by_api_name.get(api_name)
                        if not cfg:
                            continue
                        our_name, _, namespace, unit, agg, scale = cfg
                        _append_metric_points(
                            series, our_name, namespace, unit, agg, scale,
                            vm_guid, region, arm_id, base, detail,
                        )

                # Guest memory — try linux first, fall back to windows. Either
                # way, missing extensions yield an empty series which is fine.
                for our_name, metric_name, namespace, unit, agg in guest_memory_metrics:
                    try:
                        mem_resp = monitor.metrics.list(
                            resource_uri=arm_id,
                            timespan=timespan,
                            interval=_METRIC_INTERVAL,
                            metricnames=metric_name,
                            aggregation=agg,
                            metricnamespace=namespace,
                        )
                    except Exception as exc:
                        logger.debug(
                            "[azure] guest metric %s failed vm=%s: %s",
                            namespace, vm_guid, exc,
                        )
                        continue

                    if not mem_resp or not mem_resp.value:
                        continue
                    series = mem_resp.value[0]
                    # If the namespace returned any points, great — record them
                    # and stop trying the other OS namespace.
                    if _series_has_points(series):
                        _append_metric_points(
                            series, our_name, namespace, unit, agg, lambda v: v,
                            vm_guid, region, arm_id, base, detail,
                        )
                        break

            logger.info(
                "[azure] collect_metrics sub=%s: %d data points across %d VMs",
                sub_id, len(base), len(vm_map),
            )
            return base, detail

        base_all, detail_all = await _fan_out(sub_ids, _fetch_one)
        return CollectionResult(base_records=base_all, detail_records=detail_all)

    # ------------------------------------------------------------------
    # collect_alerts — Azure Monitor metric alert rules
    # ------------------------------------------------------------------

    async def collect_alerts(self, credentials: dict, regions: list[str]) -> CollectionResult:
        sub_ids = _subscription_ids(credentials)
        if not sub_ids:
            return CollectionResult(base_records=[], detail_records=[])

        def _fetch_one(sub_id: str) -> tuple[list[dict], list[dict]]:
            from azure.mgmt.monitor import MonitorManagementClient

            cred = _build_credential(credentials)
            monitor = MonitorManagementClient(cred, sub_id)

            base: list[dict] = []
            detail: list[dict] = []
            try:
                rules = list(monitor.metric_alerts.list_by_subscription())
            except Exception as exc:
                logger.warning(
                    "[azure] metric_alerts.list failed sub=%s: %s", sub_id, exc
                )
                return base, detail

            for rule in rules:
                enabled = bool(getattr(rule, "enabled", False))
                severity = getattr(rule, "severity", None)
                state = "alarm" if enabled else "ok"

                # cloud_alerts.alert_id is VARCHAR(255); Azure rule ARM IDs can
                # exceed that. Build a short, stable key that still guarantees
                # uniqueness across subscriptions + resource groups.
                rg = _resource_group_from_arm_id(rule.id) or "unknown"
                short_alert_id = f"azure:{sub_id}:{rg}:{rule.name}"[:255]

                # Metric alerts can target multiple criteria; we pick the first
                # one for the denormalised threshold/metric/operator fields and
                # stash the full list in the `scopes` JSONB column.
                metric_name = None
                metric_namespace = None
                operator = None
                threshold = None
                criteria = getattr(rule, "criteria", None)
                all_criteria = getattr(criteria, "all_of", None) if criteria else None
                if all_criteria:
                    first = all_criteria[0]
                    metric_name      = getattr(first, "metric_name", None)
                    metric_namespace = getattr(first, "metric_namespace", None)
                    operator         = getattr(first, "operator", None)
                    threshold        = getattr(first, "threshold", None)

                base.append({
                    "provider":    "azure",
                    "alert_id":    short_alert_id,
                    "name":        rule.name,
                    "state":       state,
                    "severity":    _severity_label(severity),
                    "message":     getattr(rule, "description", None),
                    "region":      _ALERT_REGION,
                    "is_resolved": not enabled,
                })
                detail.append({
                    "_alarm_arn":       rule.id,
                    "rule_id":          rule.id,
                    "enabled":          enabled,
                    "metric_namespace": metric_namespace,
                    "metric_name":      metric_name,
                    "operator":         operator,
                    "threshold":        float(threshold) if threshold is not None else None,
                    "severity":         int(severity) if severity is not None else None,
                    "scopes":           list(getattr(rule, "scopes", []) or []),
                    "description":      getattr(rule, "description", None),
                })

            logger.info(
                "[azure] collect_alerts sub=%s: %d rules", sub_id, len(base)
            )
            return base, detail

        base_all, detail_all = await _fan_out(sub_ids, _fetch_one)
        return CollectionResult(base_records=base_all, detail_records=detail_all)


# ------------------------------------------------------------------
# Internal helpers
# ------------------------------------------------------------------


async def _fan_out(
    sub_ids: list[str],
    fetch: "callable[[str], tuple[list[dict], list[dict]]]",
) -> tuple[list[dict], list[dict]]:
    """Run `fetch(sub_id)` concurrently across subscriptions via threads.

    Returns a merged (base, detail) pair in the same ordering that zip() uses
    inside the collector upsert helpers.
    """
    def _run() -> tuple[list[dict], list[dict]]:
        base_all: list[dict] = []
        detail_all: list[dict] = []
        with ThreadPoolExecutor(max_workers=min(_MAX_WORKERS, max(len(sub_ids), 1))) as pool:
            futures = {pool.submit(fetch, sid): sid for sid in sub_ids}
            for fut in as_completed(futures):
                sid = futures[fut]
                try:
                    b, d = fut.result()
                except Exception:
                    # Individual sub failures are logged inside the fetcher;
                    # here we just swallow so the other subs still surface.
                    logger.exception("[azure] fan-out failed for sub %s", sid)
                    continue
                base_all.extend(b)
                detail_all.extend(d)
        return base_all, detail_all

    return await asyncio.to_thread(_run)


def _resource_group_from_arm_id(arm_id: str | None) -> str | None:
    """Extract the resourceGroup segment from an ARM resource ID."""
    if not arm_id:
        return None
    parts = arm_id.split("/")
    try:
        i = parts.index("resourceGroups")
        return parts[i + 1]
    except (ValueError, IndexError):
        return None


def _image_reference_id(vm) -> str | None:
    sp = getattr(vm, "storage_profile", None)
    if not sp:
        return None
    img = getattr(sp, "image_reference", None)
    if not img:
        return None
    if getattr(img, "publisher", None):
        raw = f"{img.publisher}:{img.offer}:{img.sku}:{img.version or 'latest'}"
    else:
        raw = getattr(img, "id", None)
    if not raw:
        return None
    # cloud_resources.image_id is VARCHAR(100); keep marketplace triples intact.
    return raw if len(raw) <= 100 else raw[:97] + "..."


def _parse_datetime(value) -> datetime | None:
    """Coerce to an aware UTC datetime regardless of input shape."""
    if value is None:
        return None
    if isinstance(value, datetime):
        return value if value.tzinfo else value.replace(tzinfo=timezone.utc)
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except (TypeError, ValueError):
        return None


def _parse_cost_date(value) -> date:
    """Cost Management returns UsageDate as either an int (YYYYMMDD) or str."""
    if isinstance(value, int):
        s = str(value)
        return date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%Y%m%d", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M:%SZ"):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            pass
    logger.debug("[azure] _parse_cost_date: unparseable value %r, using today", value)
    return datetime.now(timezone.utc).date()


def _append_metric_points(
    series,
    our_name: str,
    namespace: str,
    unit: str,
    aggregation: str,
    scale,
    vm_guid: str,
    region: str,
    arm_id: str,
    base: list,
    detail: list,
) -> None:
    """Flatten a MetricTimeSeries into our base/detail record shape."""
    for ts in (getattr(series, "timeseries", None) or []):
        for pt in (getattr(ts, "data", None) or []):
            val = _aggregation_value(pt, aggregation)
            if val is None:
                continue
            scaled = scale(float(val))
            ts_val = getattr(pt, "time_stamp", None)
            point_time = _parse_datetime(ts_val)
            if point_time is None:
                continue
            base.append({
                "provider":      "azure",
                "resource_id":   vm_guid,
                "resource_type": "compute",
                "region":        region,
                "metric_name":   our_name,
                "metric_value":  scaled,
                "metric_unit":   unit,
                "timestamp":     point_time,
            })
            detail.append({
                "_resource_id":     vm_guid,
                "_timestamp":       point_time,
                "_metric_name":     our_name,
                "metric_namespace": namespace,
                "resource_uri":     arm_id,
                "dimensions":       _series_dimensions(ts),
                "period":           _METRIC_PERIOD_SECONDS,
                "aggregation":      aggregation,
            })


def _aggregation_value(point, aggregation: str):
    """Pluck the requested aggregation off an Azure Monitor MetricValue."""
    name = aggregation.lower()
    if name == "average":
        return getattr(point, "average", None)
    if name == "total":
        return getattr(point, "total", None)
    if name == "minimum":
        return getattr(point, "minimum", None)
    if name == "maximum":
        return getattr(point, "maximum", None)
    if name == "count":
        return getattr(point, "count", None)
    return None


def _series_has_points(series) -> bool:
    for ts in (getattr(series, "timeseries", None) or []):
        if ts.data:
            return True
    return False


def _series_dimensions(ts) -> dict[str, str] | None:
    metadata = getattr(ts, "metadatavalues", None)
    if not metadata:
        return None
    out: dict[str, str] = {}
    for m in metadata:
        key = getattr(getattr(m, "name", None), "value", None) or getattr(m, "name", None)
        val = getattr(m, "value", None)
        if key and val is not None:
            out[str(key)] = str(val)
    return out or None
