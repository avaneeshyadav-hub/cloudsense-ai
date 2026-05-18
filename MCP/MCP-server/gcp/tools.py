"""GCP MCP Tools — Compute Engine + Cloud Billing + Cloud Monitoring.

Every tool accepts an optional `credentials` dict injected by the FastAPI
chat service so each user authenticates with their own GCP service account.
See gcp_common.get_gcp_credentials / get_project_id for fallback behaviour.
"""

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Annotated, Any, Literal

from loguru import logger
from pydantic import Field

from gcp.gcp_common import get_gcp_credentials, get_project_id
from gcp.models import (
    AttachedDisk,
    BillingAnomaly,
    BillingAnomaliesResponse,
    BillingDataResponse,
    BillingEntry,
    ComputeInstance,
    CostForecastResponse,
    ListComputeInstancesResponse,
    MonitoringDataPoint,
    MonitoringMetricResponse,
    MonitoringTimeSeries,
)

_BILLING_SCOPES = ["https://www.googleapis.com/auth/cloud-platform"]
_COMPUTE_SCOPES = ["https://www.googleapis.com/auth/compute.readonly"]


def _get_billing_account(project_id: str, credentials) -> str:
    """Auto-discover billing account ID from project via Cloud Billing API."""
    from google.cloud import billing_v1

    client = billing_v1.CloudBillingClient(credentials=credentials)
    info = client.get_project_billing_info(name=f"projects/{project_id}")
    if not info.billing_enabled or not info.billing_account_name:
        raise ValueError(
            f"Billing is not enabled for project '{project_id}'. "
            "Enable billing in the GCP Console."
        )
    return info.billing_account_name


def _format_gcp_error(exc: Exception, tool: str) -> str:
    """Return a JSON error string with GCP exception classification."""
    try:
        from google.api_core import exceptions as gcp_exc
        hints: dict[type, str] = {
            gcp_exc.PermissionDenied: "Check IAM roles for the service account",
            gcp_exc.NotFound: "Resource not found — verify project_id or resource name",
            gcp_exc.InvalidArgument: "Invalid parameter — check metric_type or date format",
            gcp_exc.Unauthenticated: "Authentication failed — check service account credentials",
        }
        hint = next((v for k, v in hints.items() if isinstance(exc, k)), None)
    except ImportError:
        hint = None

    payload: dict[str, Any] = {
        "error": str(exc),
        "error_type": type(exc).__name__,
        "tool": tool,
    }
    if hint:
        payload["hint"] = hint
    return json.dumps(payload)


class GCPTools:
    """Registers GCP tools (Compute + Billing + Monitoring) with the FastMCP server."""

    def __init__(self):
        mock_path = os.path.join(os.path.dirname(__file__), "data", "mock_gcp_data.json")
        try:
            with open(mock_path) as f:
                self._mock_data = json.load(f)
            logger.info("GCP mock data loaded from mock_gcp_data.json")
        except FileNotFoundError:
            self._mock_data = None

    def _build_mock_forecast(self, forecast_days: int, confidence_level: int) -> str:
        instances = self._mock_data.get("instances", [])
        total_monthly = sum(inst["monthly_cost_usd"] for inst in instances)
        daily_rate = total_monthly / 30
        forecast_cost = round(daily_rate * forecast_days, 2)
        cl = max(50, min(99, confidence_level))
        margin = round(forecast_cost * (cl / 100) * 0.15, 2)
        now = datetime.now(timezone.utc)
        result = CostForecastResponse(
            forecast_cost=forecast_cost,
            forecast_low=round(max(0.0, forecast_cost - margin), 2),
            forecast_high=round(forecast_cost + margin, 2),
            daily_rate=round(daily_rate, 4),
            currency="USD",
            forecast_start=now.strftime("%Y-%m-%d"),
            forecast_end=(now + timedelta(days=forecast_days)).strftime("%Y-%m-%d"),
            confidence_level=cl,
            data_source="mock_estimate",
        )
        return result.model_dump_json()

    def _build_mock_billing_data(
        self, start_date: str, end_date: str, group_by_service: bool
    ) -> str:
        instances = self._mock_data.get("instances", [])
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        days = max(1, (end - start).days)

        entries: list[BillingEntry] = []
        total = 0.0
        for inst in instances:
            cost = round(inst["daily_cost_usd"] * days, 2)
            budget_amount = round(inst["monthly_cost_usd"] * (days / 30) * 1.1, 2)
            entries.append(BillingEntry(
                service=inst["service"],
                cost=cost,
                budget_amount=budget_amount,
                utilization_pct=round((cost / budget_amount) * 100, 1) if budget_amount else None,
                data_source="mock_estimate",
                currency="USD",
                start_date=start_date,
                end_date=end_date,
            ))
            total += cost

        if not group_by_service and entries:
            entries = [BillingEntry(
                service="All Services",
                cost=round(total, 2),
                budget_amount=round(sum(e.budget_amount for e in entries), 2),
                utilization_pct=None,
                data_source="mock_estimate",
                currency="USD",
                start_date=start_date,
                end_date=end_date,
            )]

        result = BillingDataResponse(
            entries=entries,
            total_cost=round(total, 2),
            currency="USD",
            period_start=start_date,
            period_end=end_date,
            project_id="mock-project",
            data_source="mock_estimate",
        )
        return result.model_dump_json()

    def _build_mock_billing_anomalies(
        self, start_date: str, end_date: str, threshold_pct: float
    ) -> str:
        instances = self._mock_data.get("instances", [])
        start = datetime.strptime(start_date, "%Y-%m-%d")
        end = datetime.strptime(end_date, "%Y-%m-%d")
        days = max(1, (end - start).days)

        anomalies: list[BillingAnomaly] = []
        for inst in instances:
            actual = round(inst["daily_cost_usd"] * days, 2)
            expected = round(inst["monthly_cost_usd"] * (days / 30), 2)
            if expected > 0:
                deviation = round(((actual - expected) / expected) * 100, 1)
                utilization = round((actual / expected) * 100, 1)
                if deviation > 0 and deviation >= threshold_pct:
                    severity = "critical" if deviation >= 50 else "warning"
                    anomalies.append(BillingAnomaly(
                        service=inst["service"],
                        expected_cost=expected,
                        actual_cost=actual,
                        deviation_pct=deviation,
                        budget_utilization_pct=utilization,
                        date=end_date,
                        severity=severity,
                    ))

        result = BillingAnomaliesResponse(
            anomalies=anomalies,
            count=len(anomalies),
            project_id="mock-project",
            data_source="mock_estimate",
        )
        return result.model_dump_json()

    def register(self, mcp):
        mcp.tool(name="list_compute_instances")(self.list_compute_instances)
        mcp.tool(name="get_billing_data")(self.get_billing_data)
        mcp.tool(name="get_monitoring_metric")(self.get_monitoring_metric)
        mcp.tool(name="get_cost_forecast_gcp")(self.get_cost_forecast)
        mcp.tool(name="get_billing_anomalies")(self.get_billing_anomalies)

    # ── Tool: list_compute_instances ─────────────────────────────────────────

    async def list_compute_instances(
        self,
        region: Annotated[
            str | None,
            Field(
                description=(
                    "Optional region filter (e.g. 'us-central1'). "
                    "If omitted, returns VMs from every zone in the project."
                )
            ),
        ] = None,
        status_filter: Annotated[
            str | None,
            Field(
                description=(
                    "Optional status filter (e.g. 'RUNNING', 'TERMINATED'). "
                    "If omitted, returns all statuses."
                )
            ),
        ] = None,
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user GCP credentials payload (injected by the backend)"),
        ] = None,
    ) -> str:
        """List Compute Engine VM instances across the project using aggregatedList.

        Returns rich instance data matching the real GCP Compute Engine API:
        cpu_platform, scheduling (preemptible/provisioning_model), attached disks
        with sizes, network tags, last start/stop timestamps, and service account.
        """
        # ── MOCK: return dummy data directly ────────────────────────────────
        instances_raw = self._mock_data.get("instances", [])
        instances: list[ComputeInstance] = []
        for inst in instances_raw:
            if region and not inst["zone"].startswith(f"{region}-"):
                continue
            if status_filter and inst["status"] != status_filter.upper():
                continue
            instances.append(ComputeInstance(
                instance_name=inst["name"],
                instance_id=inst["id"],
                machine_type=inst["machine_type"],
                status=inst["status"],
                zone=inst["zone"],
                network_ip=inst["internal_ip"],
                external_ip=inst["external_ip"],
                creation_timestamp=inst["creation_timestamp"],
                last_start_timestamp=None,
                last_stop_timestamp=None,
                cpu_platform=None,
                preemptible=False,
                provisioning_model="STANDARD",
                on_host_maintenance=None,
                tags=[],
                disks=[AttachedDisk(
                    index=0,
                    boot=True,
                    disk_size_gb=inst["disk_size_gb"],
                    disk_type="PERSISTENT",
                    mode="READ_WRITE",
                    interface="SCSI",
                    auto_delete=True,
                )],
                service_account=None,
                self_link=None,
                labels={},
            ))
        result = ListComputeInstancesResponse(
            instances=instances,
            count=len(instances),
            project_id="mock-project",
        )
        return result.model_dump_json()
        # ── END MOCK ─────────────────────────────────────────────────────────

        # try:
        #     from google.cloud import compute_v1

        #     project_id = get_project_id(credentials)
        #     creds = get_gcp_credentials(credentials, scopes=_COMPUTE_SCOPES)
        #     client = compute_v1.InstancesClient(credentials=creds)

        #     req = compute_v1.AggregatedListInstancesRequest(
        #         project=project_id, max_results=500
        #     )

        #     instances: list[ComputeInstance] = []
        #     for zone_path, scoped in client.aggregated_list(request=req):
        #         vms = getattr(scoped, "instances", None) or []
        #         if not vms:
        #             continue
        #         zone = zone_path.split("/", 1)[1] if "/" in zone_path else zone_path

        #         if region and not zone.startswith(f"{region}-"):
        #             continue

        #         for vm in vms:
        #             if status_filter and vm.status != status_filter.upper():
        #                 continue

        #             machine_type = vm.machine_type.rsplit("/", 1)[-1] if vm.machine_type else ""

        #             internal_ip = None
        #             external_ip = None
        #             for iface in vm.network_interfaces or []:
        #                 internal_ip = internal_ip or iface.network_i_p or None
        #                 for ac in iface.access_configs or []:
        #                     external_ip = external_ip or ac.nat_i_p or None

        #             # scheduling fields
        #             sched = vm.scheduling
        #             preemptible = sched.preemptible if sched else False
        #             provisioning_model = (
        #                 sched.provisioning_model or "STANDARD"
        #             ) if sched else "STANDARD"
        #             on_host_maintenance = sched.on_host_maintenance if sched else None

        #             # attached disks
        #             disks: list[AttachedDisk] = []
        #             for d in vm.disks or []:
        #                 disks.append(AttachedDisk(
        #                     index=d.index,
        #                     boot=d.boot,
        #                     disk_size_gb=str(d.disk_size_gb) if d.disk_size_gb else None,
        #                     disk_type=d.type_ or "PERSISTENT",
        #                     mode=d.mode or "READ_WRITE",
        #                     interface=d.interface or "SCSI",
        #                     auto_delete=d.auto_delete,
        #                 ))

        #             # service account
        #             sa_email = (
        #                 vm.service_accounts[0].email
        #                 if vm.service_accounts
        #                 else None
        #             )

        #             instances.append(
        #                 ComputeInstance(
        #                     instance_name=vm.name,
        #                     instance_id=str(vm.id),
        #                     machine_type=machine_type,
        #                     status=vm.status,
        #                     zone=zone,
        #                     network_ip=internal_ip,
        #                     external_ip=external_ip,
        #                     creation_timestamp=vm.creation_timestamp or None,
        #                     last_start_timestamp=vm.last_start_timestamp or None,
        #                     last_stop_timestamp=vm.last_stop_timestamp or None,
        #                     cpu_platform=vm.cpu_platform or None,
        #                     preemptible=preemptible,
        #                     provisioning_model=provisioning_model,
        #                     on_host_maintenance=on_host_maintenance,
        #                     tags=list(vm.tags.items) if (vm.tags and vm.tags.items) else [],
        #                     disks=disks,
        #                     service_account=sa_email,
        #                     self_link=vm.self_link or None,
        #                     labels=dict(vm.labels) if vm.labels else {},
        #                 )
        #             )

        #     result = ListComputeInstancesResponse(
        #         instances=instances,
        #         count=len(instances),
        #         project_id=project_id,
        #     )
        #     return result.model_dump_json()

        # except Exception as exc:
        #     logger.error(f"list_compute_instances failed: {exc}")
        #     return _format_gcp_error(exc, "list_compute_instances")

    # ── Tool: get_billing_data ───────────────────────────────────────────────

    async def get_billing_data(
        self,
        start_date: Annotated[str, Field(description="Start date YYYY-MM-DD")],
        end_date: Annotated[str, Field(description="End date YYYY-MM-DD")],
        group_by_service: Annotated[
            bool, Field(description="Break down costs by GCP service / budget")
        ] = True,
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user GCP credentials payload (injected by the backend)"),
        ] = None,
    ) -> str:
        """Retrieve GCP billing data via Cloud Billing Budget API.

        Note: The GCP Budget API does not expose actual real-time spend.
        When threshold_rules with spendBasis=CURRENT_SPEND exist, this tool
        estimates actual spend from the highest triggered threshold percentage.
        The data_source field in each entry indicates which method was used:
          - 'budget_threshold_estimate': estimated from CURRENT_SPEND threshold rules
          - 'budget_allocation': raw configured budget ceiling (no spend data available)
        """
        # ── MOCK: return dummy data directly ────────────────────────────────
        return self._build_mock_billing_data(start_date, end_date, group_by_service)
        # ── END MOCK ─────────────────────────────────────────────────────────

        # try:
        #     from google.cloud.billing import budgets_v1

        #     project_id = get_project_id(credentials)
        #     creds = get_gcp_credentials(credentials, scopes=_BILLING_SCOPES)

        #     billing_account = _get_billing_account(project_id, creds)

        #     budget_client = budgets_v1.BudgetServiceClient(credentials=creds)
        #     budgets = list(budget_client.list_budgets(parent=billing_account))

        #     entries: list[BillingEntry] = []
        #     total = 0.0

        #     for budget in budgets:
        #         if not (budget.amount and budget.amount.specified_amount):
        #             continue

        #         budget_amount = float(budget.amount.specified_amount.units or 0)
        #         currency = budget.amount.specified_amount.currency_code or "USD"

        #         # Try to estimate actual spend from CURRENT_SPEND threshold rules
        #         estimated_spend = 0.0
        #         data_source = "budget_allocation"
        #         for rule in budget.threshold_rules or []:
        #             spend_basis = getattr(rule, "spend_basis", None)
        #             if spend_basis is not None and str(spend_basis) == "CURRENT_SPEND":
        #                 pct = float(rule.threshold_percent or 0)
        #                 candidate = budget_amount * pct
        #                 if candidate > estimated_spend:
        #                     estimated_spend = candidate
        #                     data_source = "budget_threshold_estimate"

        #         cost = estimated_spend if estimated_spend > 0 else budget_amount
        #         utilization_pct = round((cost / budget_amount) * 100, 1) if budget_amount > 0 else None

        #         entries.append(BillingEntry(
        #             service=budget.display_name or "Unnamed Budget",
        #             cost=round(cost, 2),
        #             budget_amount=round(budget_amount, 2),
        #             utilization_pct=utilization_pct,
        #             data_source=data_source,
        #             currency=currency,
        #             start_date=start_date,
        #             end_date=end_date,
        #         ))
        #         total += cost

        #     # Respect group_by_service flag
        #     if not group_by_service and entries:
        #         currency_code = entries[0].currency if entries else "USD"
        #         entries = [BillingEntry(
        #             service="All Services",
        #             cost=round(total, 2),
        #             budget_amount=round(sum(e.budget_amount for e in entries), 2),
        #             utilization_pct=None,
        #             data_source="budget_allocation",
        #             currency=currency_code,
        #             start_date=start_date,
        #             end_date=end_date,
        #         )]

        #     overall_source = (
        #         "budget_threshold_estimate"
        #         if any(e.data_source == "budget_threshold_estimate" for e in entries)
        #         else "budget_allocation"
        #     )

        #     result = BillingDataResponse(
        #         entries=entries,
        #         total_cost=round(total, 2),
        #         currency="USD",
        #         period_start=start_date,
        #         period_end=end_date,
        #         project_id=project_id,
        #         data_source=overall_source,
        #     )
        #     return result.model_dump_json()

        # except Exception as exc:
        #     logger.error(f"get_billing_data failed: {exc}")
        #     if self._mock_data:
        #         logger.info("Falling back to mock data for get_billing_data")
        #         return self._build_mock_billing_data(start_date, end_date, group_by_service)
        #     return _format_gcp_error(exc, "get_billing_data")

    # ── Tool: get_monitoring_metric ──────────────────────────────────────────

    async def get_monitoring_metric(
        self,
        metric_type: Annotated[
            str,
            Field(
                description=(
                    "Full Cloud Monitoring metric type. "
                    "Examples: 'compute.googleapis.com/instance/cpu/utilization', "
                    "'monitoring.googleapis.com/uptime_check/check_passed'"
                )
            ),
        ],
        resource_type: Annotated[
            str,
            Field(description="Monitored resource type, e.g. 'gce_instance', 'global'"),
        ] = "gce_instance",
        minutes_back: Annotated[
            int,
            Field(description="How many minutes of history to retrieve (default 60)"),
        ] = 60,
        aggregation: Annotated[
            Literal["MEAN", "MAX", "MIN", "SUM"],
            Field(description="Aggregation function"),
        ] = "MEAN",
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user GCP credentials payload (injected by the backend)"),
        ] = None,
    ) -> str:
        """Fetch Cloud Monitoring metric time series data.

        Returns data grouped per resource (matching the real timeSeries.list API),
        so each series includes resource_labels (instance_id, zone) and metric_labels
        (instance_name) alongside its points. This allows callers to distinguish
        metrics per VM rather than receiving a single merged point list.
        """
        # ── MOCK: return dummy data directly ────────────────────────────────
        instances_raw = self._mock_data.get("instances", [])
        now = datetime.now(timezone.utc)
        time_series_list: list[MonitoringTimeSeries] = []
        for inst in instances_raw:
            pts = []
            for i in range(min(minutes_back, 10)):
                ts = now - timedelta(minutes=i)
                pts.append(MonitoringDataPoint(
                    timestamp=ts.isoformat(),
                    value=round(inst.get("cpu_utilization_mean", 0.1), 6),
                ))
            time_series_list.append(MonitoringTimeSeries(
                metric_type=metric_type,
                metric_labels={"instance_name": inst["name"]},
                resource_type=resource_type,
                resource_labels={"instance_id": inst["id"], "zone": inst["zone"]},
                metric_kind="GAUGE",
                value_type="DOUBLE",
                unit=None,
                points=pts,
            ))
        result = MonitoringMetricResponse(
            metric_type=metric_type,
            resource_type=resource_type,
            time_series=time_series_list,
            series_count=len(time_series_list),
            total_points=sum(len(s.points) for s in time_series_list),
        )
        return result.model_dump_json()
        # ── END MOCK ─────────────────────────────────────────────────────────

        # try:
        #     from google.cloud import monitoring_v3

        #     project_id = get_project_id(credentials)
        #     creds = get_gcp_credentials(credentials)
        #     client = monitoring_v3.MetricServiceClient(credentials=creds)

        #     now = datetime.now(timezone.utc)
        #     start = now - timedelta(minutes=minutes_back)

        #     interval = monitoring_v3.TimeInterval(
        #         end_time={"seconds": int(now.timestamp())},
        #         start_time={"seconds": int(start.timestamp())},
        #     )

        #     aggregation_obj = monitoring_v3.Aggregation(
        #         alignment_period={"seconds": 60},
        #         per_series_aligner=getattr(
        #             monitoring_v3.Aggregation.Aligner,
        #             f"ALIGN_{aggregation}",
        #             monitoring_v3.Aggregation.Aligner.ALIGN_MEAN,
        #         ),
        #     )

        #     results = client.list_time_series(
        #         request={
        #             "name": f"projects/{project_id}",
        #             "filter": (
        #                 f'metric.type = "{metric_type}" '
        #                 f'AND resource.type = "{resource_type}"'
        #             ),
        #             "interval": interval,
        #             "view": monitoring_v3.ListTimeSeriesRequest.TimeSeriesView.FULL,
        #             "aggregation": aggregation_obj,
        #         }
        #     )

        #     time_series_list: list[MonitoringTimeSeries] = []
        #     for series in results:
        #         resource_labels = dict(series.resource.labels) if series.resource else {}
        #         metric_labels = dict(series.metric.labels) if series.metric else {}

        #         # Newer SDK versions return int enum values; resolve to name via protobuf enum.
        #         from google.api.metric_pb2 import MetricDescriptor as _MD
        #         mk = series.metric_kind
        #         vt = series.value_type
        #         metric_kind = (
        #             mk.name if hasattr(mk, "name")
        #             else _MD.MetricKind.Name(mk) if mk else None
        #         )
        #         value_type = (
        #             vt.name if hasattr(vt, "name")
        #             else _MD.ValueType.Name(vt) if vt else None
        #         )

        #         pts: list[MonitoringDataPoint] = []
        #         for point in series.points:
        #             ts = point.interval.end_time
        #             val = (
        #                 point.value.double_value
        #                 or float(point.value.int64_value or 0)
        #                 or (1.0 if point.value.bool_value else 0.0)
        #             )
        #             pts.append(MonitoringDataPoint(
        #                 timestamp=(
        #                     ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
        #                 ),
        #                 value=round(float(val), 6),
        #             ))

        #         time_series_list.append(MonitoringTimeSeries(
        #             metric_type=series.metric.type if series.metric else metric_type,
        #             metric_labels=metric_labels,
        #             resource_type=series.resource.type if series.resource else resource_type,
        #             resource_labels=resource_labels,
        #             metric_kind=metric_kind,
        #             value_type=value_type,
        #             unit=getattr(series, "unit", None) or None,
        #             points=pts,
        #         ))

        #     result = MonitoringMetricResponse(
        #         metric_type=metric_type,
        #         resource_type=resource_type,
        #         time_series=time_series_list,
        #         series_count=len(time_series_list),
        #         total_points=sum(len(s.points) for s in time_series_list),
        #     )
        #     return result.model_dump_json()

        # except Exception as exc:
        #     logger.error(f"get_monitoring_metric failed: {exc}")
        #     return _format_gcp_error(exc, "get_monitoring_metric")

    # ── Tool: get_cost_forecast_gcp ──────────────────────────────────────────

    async def get_cost_forecast(
        self,
        forecast_days: Annotated[
            int, Field(description="Days to forecast (default 30)")
        ] = 30,
        confidence_level: Annotated[
            int, Field(description="Confidence level 50-99 (default 80)")
        ] = 80,
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user GCP credentials payload (injected by the backend)"),
        ] = None,
    ) -> str:
        """Estimate future GCP costs based on configured budget amounts.

        Returns forecast_low and forecast_high bounds derived from the
        confidence_level — higher confidence produces a wider range.
        data_source is always 'budget_allocation_estimate' because GCP Budget
        API provides no actual spend data; real forecasting requires BigQuery
        billing export.
        """
        # ── MOCK: return dummy data directly ────────────────────────────────
        return self._build_mock_forecast(forecast_days, confidence_level)
        # ── END MOCK ─────────────────────────────────────────────────────────

        # try:
        #     from google.cloud.billing import budgets_v1

        #     project_id = get_project_id(credentials)
        #     creds = get_gcp_credentials(credentials, scopes=_BILLING_SCOPES)

        #     billing_account = _get_billing_account(project_id, creds)

        #     budget_client = budgets_v1.BudgetServiceClient(credentials=creds)
        #     budgets = list(budget_client.list_budgets(parent=billing_account))

        #     total_monthly = sum(
        #         float(b.amount.specified_amount.units or 0)
        #         for b in budgets
        #         if b.amount and b.amount.specified_amount
        #     )

        #     daily_rate = total_monthly / 30 if total_monthly else 0
        #     forecast_cost = round(daily_rate * forecast_days, 2)

        #     # confidence_level drives the uncertainty band (wider at higher confidence)
        #     cl = max(50, min(99, confidence_level))
        #     margin = round(forecast_cost * (cl / 100) * 0.15, 2)

        #     now = datetime.now(timezone.utc)
        #     result = CostForecastResponse(
        #         forecast_cost=forecast_cost,
        #         forecast_low=round(max(0.0, forecast_cost - margin), 2),
        #         forecast_high=round(forecast_cost + margin, 2),
        #         daily_rate=round(daily_rate, 4),
        #         currency="USD",
        #         forecast_start=now.strftime("%Y-%m-%d"),
        #         forecast_end=(now + timedelta(days=forecast_days)).strftime("%Y-%m-%d"),
        #         confidence_level=cl,
        #         data_source="budget_allocation_estimate",
        #     )
        #     return result.model_dump_json()

        # except Exception as exc:
        #     logger.error(f"get_cost_forecast_gcp failed: {exc}")
        #     if self._mock_data:
        #         logger.info("Falling back to mock data for get_cost_forecast_gcp")
        #         return self._build_mock_forecast(forecast_days, confidence_level)
        #     return _format_gcp_error(exc, "get_cost_forecast_gcp")

    # ── Tool: get_billing_anomalies ──────────────────────────────────────────

    async def get_billing_anomalies(
        self,
        start_date: Annotated[str, Field(description="Start date YYYY-MM-DD")],
        end_date: Annotated[str, Field(description="End date YYYY-MM-DD")],
        threshold_pct: Annotated[
            float,
            Field(description="Minimum over-budget deviation % to flag as anomaly (default 20)"),
        ] = 20.0,
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user GCP credentials payload (injected by the backend)"),
        ] = None,
    ) -> str:
        """Detect GCP billing anomalies — flags budgets whose estimated spend exceeds
        the configured budget amount by at least threshold_pct percent.

        Spend is estimated from threshold_rules with spendBasis=CURRENT_SPEND.
        Only over-budget entries are flagged (positive deviation); under-budget
        is expected normal behaviour and is not an anomaly.
        """
        # ── MOCK: return dummy data directly ────────────────────────────────
        return self._build_mock_billing_anomalies(start_date, end_date, threshold_pct)
        # ── END MOCK ─────────────────────────────────────────────────────────

        # try:
        #     from google.cloud.billing import budgets_v1

        #     project_id = get_project_id(credentials)
        #     creds = get_gcp_credentials(credentials, scopes=_BILLING_SCOPES)

        #     billing_account = _get_billing_account(project_id, creds)

        #     budget_client = budgets_v1.BudgetServiceClient(credentials=creds)
        #     budgets = list(budget_client.list_budgets(parent=billing_account))

        #     anomalies: list[BillingAnomaly] = []
        #     for budget in budgets:
        #         if not (budget.amount and budget.amount.specified_amount):
        #             continue

        #         budget_amount = float(budget.amount.specified_amount.units or 0)
        #         if budget_amount <= 0:
        #             continue

        #         # Estimate spend from CURRENT_SPEND threshold rules
        #         current_spend = 0.0
        #         for rule in budget.threshold_rules or []:
        #             spend_basis = getattr(rule, "spend_basis", None)
        #             if spend_basis is not None and str(spend_basis) == "CURRENT_SPEND":
        #                 pct = float(rule.threshold_percent or 0)
        #                 current_spend = max(current_spend, budget_amount * pct)

        #         # Fall back to max threshold_percent regardless of basis
        #         if current_spend == 0.0 and budget.threshold_rules:
        #             max_pct = max(
        #                 float(r.threshold_percent or 0) for r in budget.threshold_rules
        #             )
        #             current_spend = budget_amount * max_pct

        #         utilization_pct = (current_spend / budget_amount) * 100
        #         deviation = ((current_spend - budget_amount) / budget_amount) * 100

        #         # Only flag OVER-budget entries (positive deviation)
        #         if deviation > 0 and deviation >= threshold_pct:
        #             anomalies.append(BillingAnomaly(
        #                 service=budget.display_name or "Unknown",
        #                 expected_cost=round(budget_amount, 2),
        #                 actual_cost=round(current_spend, 2),
        #                 deviation_pct=round(deviation, 1),
        #                 budget_utilization_pct=round(utilization_pct, 1),
        #                 date=start_date,
        #                 severity="critical" if deviation >= 50 else "warning",
        #             ))

        #     result = BillingAnomaliesResponse(
        #         anomalies=anomalies,
        #         count=len(anomalies),
        #         project_id=project_id,
        #         data_source="budget_threshold_estimate",
        #     )
        #     return result.model_dump_json()

        # except Exception as exc:
        #     logger.error(f"get_billing_anomalies failed: {exc}")
        #     if self._mock_data:
        #         logger.info("Falling back to mock data for get_billing_anomalies")
        #         return self._build_mock_billing_anomalies(start_date, end_date, threshold_pct)
        #     return _format_gcp_error(exc, "get_billing_anomalies")@