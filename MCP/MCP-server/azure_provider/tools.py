"""Azure MCP Tools — pricing, VM inventory, billing, and cost forecast.

- `get_azure_pricing` hits the public Azure Retail Prices REST API and needs no
  authentication (ported from Azure.Mcp.Tools.Pricing).
- `list_azure_vms`, `get_azure_billing`, and `get_azure_cost_forecast` now use
  live Azure SDK calls. They require an injected Service Principal.

The previous mock-data fallback and the `get_azure_billing_anomalies` tool were
removed — Azure has no native anomaly-detection endpoint, and producing made-up
numbers misleads the LLM. Real anomaly analysis happens elsewhere in the stack
on top of the billing data surfaced here.
"""

from __future__ import annotations

import asyncio
import json
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import date, datetime, timedelta, timezone
from typing import Annotated, Any, Literal

import requests
from loguru import logger
from pydantic import Field

from azure_provider.azure_common import (
    AzureCredentialsMissingError,
    get_azure_credentials,
    get_subscription_id,
    get_subscription_ids,
)
from azure_provider.models import (
    AzureVM,
    BillingDataResponse,
    BillingEntry,
    CostForecastResponse,
    ListAzureVMsResponse,
    MetricPoint,
    MetricSeries,
    PriceItem,
    PricingResponse,
    SavingsPlanPrice,
    VMMetricsResponse,
)

# ── Billing group_by -> Azure Cost Management dimension ──────────────────────
_BILLING_GROUP_BY_DIMENSION: dict[str, str | None] = {
    "service": "ServiceName",
    "resource": "ResourceId",
    "resource_group": "ResourceGroupName",
    "location": "ResourceLocation",
    "none": None,
}

_PRICING_API_URL = "https://prices.azure.com/api/retail/prices"
_PRICING_MAX_RESULTS = 100
_MAX_SUB_WORKERS = 8


def _escape_odata(value: str) -> str:
    """Escape single quotes in OData filter values (mirrors C# EscapeODataValue)."""
    return value.replace("'", "''")


def _build_odata_filter(
    sku: str | None,
    service: str | None,
    region: str | None,
    service_family: str | None,
    price_type: str | None,
    raw_filter: str | None,
) -> str | None:
    parts: list[str] = []
    if sku:
        parts.append(f"armSkuName eq '{_escape_odata(sku)}'")
    if service:
        parts.append(f"serviceName eq '{_escape_odata(service)}'")
    if region:
        parts.append(f"armRegionName eq '{_escape_odata(region)}'")
    if service_family:
        parts.append(f"serviceFamily eq '{_escape_odata(service_family)}'")
    if price_type:
        parts.append(f"priceType eq '{_escape_odata(price_type)}'")
    if raw_filter:
        parts.append(raw_filter)
    return " and ".join(parts) if parts else None


def _map_api_item(item: dict) -> PriceItem:
    savings_plan_raw = item.get("savingsPlan") or []
    savings = [
        SavingsPlanPrice(
            term=sp.get("term"),
            unit_price=float(sp.get("unitPrice", 0)),
            retail_price=float(sp.get("retailPrice", 0)),
        )
        for sp in savings_plan_raw
    ] or None

    return PriceItem(
        arm_sku_name=item.get("armSkuName"),
        sku_name=item.get("skuName"),
        product_name=item.get("productName"),
        service_name=item.get("serviceName"),
        service_family=item.get("serviceFamily"),
        region=item.get("armRegionName"),
        location=item.get("location"),
        retail_price=float(item.get("retailPrice", 0)),
        unit_price=float(item.get("unitPrice", 0)),
        currency_code=item.get("currencyCode"),
        unit_of_measure=item.get("unitOfMeasure"),
        price_type=item.get("type"),
        reservation_term=item.get("reservationTerm"),
        effective_start_date=item.get("effectiveStartDate"),
        meter_name=item.get("meterName"),
        meter_id=item.get("meterId"),
        is_primary_meter_region=bool(item.get("isPrimaryMeterRegion", False)),
        savings_plan=savings,
    )


def _power_state(instance_view) -> str:
    """Extract 'running' / 'deallocated' / ... from an instance view object."""
    statuses = getattr(instance_view, "statuses", None) or []
    for s in statuses:
        code = getattr(s, "code", None) or ""
        if code.startswith("PowerState/"):
            return code.split("/", 1)[1].lower()
    return "unknown"


def _resource_group(arm_id: str | None) -> str:
    if not arm_id:
        return ""
    parts = arm_id.split("/")
    try:
        i = parts.index("resourceGroups")
        return parts[i + 1]
    except (ValueError, IndexError):
        return ""


def _error_json(message: str, **extra) -> str:
    payload = {"error": message}
    payload.update(extra)
    return json.dumps(payload)


class AzureTools:
    """Registers Azure tools (Pricing + VM + Billing) with the FastMCP server."""

    def register(self, mcp) -> None:
        mcp.tool(name="get_azure_pricing")(self.get_azure_pricing)
        mcp.tool(name="list_azure_vms")(self.list_azure_vms)
        mcp.tool(name="get_azure_billing")(self.get_azure_billing)
        mcp.tool(name="get_azure_cost_forecast")(self.get_azure_cost_forecast)
        mcp.tool(name="get_azure_vm_metrics")(self.get_azure_vm_metrics)

    # ── Tool: get_azure_pricing ───────────────────────────────────────────────

    async def get_azure_pricing(
        self,
        sku: Annotated[
            str | None,
            Field(description="ARM SKU name, e.g. 'Standard_D4s_v5'. At least one filter required."),
        ] = None,
        service: Annotated[
            str | None,
            Field(description="Azure service name, e.g. 'Virtual Machines', 'Azure Storage'."),
        ] = None,
        region: Annotated[
            str | None,
            Field(description="Azure region, e.g. 'eastus', 'westeurope'."),
        ] = None,
        service_family: Annotated[
            str | None,
            Field(description="Service family, e.g. 'Compute', 'Storage', 'Databases'."),
        ] = None,
        price_type: Annotated[
            str | None,
            Field(description="Price type: 'Consumption', 'Reservation', or 'DevTestConsumption'."),
        ] = None,
        currency: Annotated[
            str,
            Field(description="Currency code (default 'USD')."),
        ] = "USD",
        filter: Annotated[
            str | None,
            Field(description="Raw OData filter for advanced queries, appended to other filters."),
        ] = None,
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user Azure credentials (injected by the backend; not required for pricing)."),
        ] = None,
    ) -> str:
        """Fetch Azure retail pricing from the public Azure Retail Prices API.

        No authentication required — the API is publicly accessible.
        At least one filter parameter must be provided.
        """
        try:
            odata_filter = _build_odata_filter(sku, service, region, service_family, price_type, filter)
            if not odata_filter:
                return _error_json(
                    "At least one filter is required. "
                    "Provide sku, service, region, service_family, price_type, or filter."
                )

            params: dict[str, str] = {
                "$filter": odata_filter,
                "currencyCode": currency,
            }

            # Run the blocking HTTP pagination in a worker thread so we do not
            # stall the MCP server's asyncio event loop while other tools wait.
            items = await asyncio.to_thread(_fetch_pricing_pages_sync, params)

            result = PricingResponse(items=items, count=len(items), currency=currency)
            return result.model_dump_json()

        except Exception as exc:
            logger.error(f"get_azure_pricing failed: {exc}")
            return _error_json(str(exc))

    # ── Tool: list_azure_vms ─────────────────────────────────────────────────

    async def list_azure_vms(
        self,
        resource_group: Annotated[
            str | None,
            Field(description="Filter by resource group name (optional)."),
        ] = None,
        status_filter: Annotated[
            str | None,
            Field(description="Filter by status: 'running' or 'deallocated' (optional)."),
        ] = None,
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user Azure credentials payload (injected by the backend)."),
        ] = None,
    ) -> str:
        """List Azure Virtual Machines across every accessible subscription."""
        try:
            sub_ids = get_subscription_ids(credentials)
            if not sub_ids:
                return _error_json(
                    "No Azure subscription is configured for this user. Save an "
                    "Azure Service Principal with at least one subscription before "
                    "calling this tool."
                )

            try:
                cred = get_azure_credentials(credentials)
            except AzureCredentialsMissingError as exc:
                return _error_json(str(exc))

            vms = await asyncio.to_thread(
                _list_vms_sync, cred, sub_ids, resource_group, status_filter
            )
            result = ListAzureVMsResponse(
                vms=vms,
                count=len(vms),
                subscription_id=sub_ids[0],
                subscription_ids=list(sub_ids),
            )
            return result.model_dump_json()

        except Exception as exc:
            logger.exception("list_azure_vms failed")
            return _error_json(str(exc))

    # ── Tool: get_azure_billing ──────────────────────────────────────────────

    async def get_azure_billing(
        self,
        start_date: Annotated[str, Field(description="Start date YYYY-MM-DD")],
        end_date: Annotated[str, Field(description="End date YYYY-MM-DD")],
        group_by: Annotated[
            Literal["service", "resource", "resource_group", "location", "none"],
            Field(
                description=(
                    "Dimension to break costs down by: 'service' (Azure service name, "
                    "default), 'resource' (per-resource ARM id — use this for per-VM "
                    "cost), 'resource_group', 'location', or 'none' (totals only, "
                    "daily granularity)."
                )
            ),
        ] = "service",
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user Azure credentials payload (injected by the backend)."),
        ] = None,
    ) -> str:
        """Retrieve actual costs for the window via the Cost Management API.

        The returned `entries[*].service` field carries whichever dimension was
        grouped by (service name, ARM resource id, resource group, or location)
        — the top-level `group_by` field identifies which.
        """
        try:
            sub_ids = get_subscription_ids(credentials)
            if not sub_ids:
                return _error_json(
                    "No Azure subscription is configured for this user."
                )

            try:
                cred = get_azure_credentials(credentials)
            except AzureCredentialsMissingError as exc:
                return _error_json(str(exc))

            try:
                window_start = _parse_date(start_date)
                window_end = _parse_date(end_date)
            except ValueError as exc:
                return _error_json(f"Invalid date: {exc}")

            dimension = _BILLING_GROUP_BY_DIMENSION.get(group_by)
            if group_by not in _BILLING_GROUP_BY_DIMENSION:
                return _error_json(
                    f"Invalid group_by '{group_by}'. "
                    f"Use one of: {sorted(_BILLING_GROUP_BY_DIMENSION)}."
                )

            entries, total, currency = await asyncio.to_thread(
                _query_costs_sync,
                cred,
                sub_ids,
                window_start,
                window_end,
                dimension,
            )
            result = BillingDataResponse(
                entries=entries,
                total_cost=round(total, 2),
                currency=currency,
                period_start=start_date,
                period_end=end_date,
                subscription_id=sub_ids[0],
                group_by=group_by,
            )
            return result.model_dump_json()

        except Exception as exc:
            logger.exception("get_azure_billing failed")
            return _error_json(str(exc))

    # ── Tool: get_azure_vm_metrics ───────────────────────────────────────────

    async def get_azure_vm_metrics(
        self,
        vm_name: Annotated[
            str,
            Field(description="VM name (as returned by list_azure_vms)."),
        ],
        resource_group: Annotated[
            str | None,
            Field(
                description=(
                    "Resource group the VM lives in. Optional — if omitted, the "
                    "tool scans all accessible subscriptions to locate the VM. "
                    "Providing it avoids the scan and speeds up the call."
                )
            ),
        ] = None,
        subscription_id: Annotated[
            str | None,
            Field(
                description=(
                    "Subscription id to search in. Optional — if omitted, all "
                    "subscriptions on the credential are searched."
                )
            ),
        ] = None,
        metric_names: Annotated[
            list[str],
            Field(
                description=(
                    "Azure Monitor metric names. Defaults to ['Percentage CPU']. "
                    "Common choices: 'Percentage CPU', 'Network In Total', "
                    "'Network Out Total', 'Disk Read Bytes', 'Disk Write Bytes', "
                    "'Disk Read Operations/Sec', 'Disk Write Operations/Sec', "
                    "'Available Memory Bytes' (guest OS agent required)."
                )
            ),
        ] = ["Percentage CPU"],
        minutes_back: Annotated[
            int,
            Field(description="How many minutes of history to retrieve (default 60)."),
        ] = 60,
        aggregation: Annotated[
            Literal["Average", "Maximum", "Minimum", "Total", "Count"],
            Field(description="Aggregation function over each interval (default 'Average')."),
        ] = "Average",
        interval: Annotated[
            Literal["PT1M", "PT5M", "PT15M", "PT30M", "PT1H", "PT6H", "PT12H", "P1D"],
            Field(
                description=(
                    "ISO-8601 interval granularity (e.g. 'PT1M'=1min, 'PT5M'=5min, "
                    "'PT1H'=1hour). Default 'PT5M'."
                )
            ),
        ] = "PT5M",
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user Azure credentials payload (injected by the backend)."),
        ] = None,
    ) -> str:
        """Fetch Azure Monitor platform metrics for a single Virtual Machine.

        Use this to answer "what is the CPU / network / disk utilisation of
        VM X?" style questions. Caller must pass a VM name that `list_azure_vms`
        would return. When the VM spans subscriptions or groups, either
        `resource_group` + `subscription_id` together or neither can be supplied.
        """
        try:
            sub_ids = get_subscription_ids(credentials)
            if not sub_ids:
                return _error_json(
                    "No Azure subscription is configured for this user."
                )
            if subscription_id:
                if subscription_id not in sub_ids:
                    return _error_json(
                        f"Subscription '{subscription_id}' is not accessible with "
                        "the configured credentials."
                    )
                search_subs = [subscription_id]
            else:
                search_subs = list(sub_ids)

            try:
                cred = get_azure_credentials(credentials)
            except AzureCredentialsMissingError as exc:
                return _error_json(str(exc))

            result = await asyncio.to_thread(
                _vm_metrics_sync,
                cred,
                search_subs,
                vm_name,
                resource_group,
                list(metric_names) if metric_names else ["Percentage CPU"],
                int(minutes_back),
                aggregation,
                interval,
            )
            if result is None:
                return _error_json(
                    f"VM '{vm_name}' was not found in the searched subscription(s). "
                    "Verify the name via list_azure_vms, and pass resource_group + "
                    "subscription_id if you already know them."
                )
            return result.model_dump_json()

        except Exception as exc:
            logger.exception("get_azure_vm_metrics failed")
            return _error_json(str(exc))

    # ── Tool: get_azure_cost_forecast ────────────────────────────────────────

    async def get_azure_cost_forecast(
        self,
        forecast_days: Annotated[
            int, Field(description="Number of days to forecast (default 30)")
        ] = 30,
        confidence_level: Annotated[
            int, Field(description="Confidence level 50-99 (default 80)")
        ] = 80,
        credentials: Annotated[
            dict[str, Any] | None,
            Field(description="Per-user Azure credentials payload (injected by the backend)."),
        ] = None,
    ) -> str:
        """Project near-term Azure spend using the Cost Management Forecast API.

        Falls back to a simple linear extrapolation of the last 30 days of
        actuals when the forecast endpoint is not enabled for the tenant.
        """
        try:
            sub_ids = get_subscription_ids(credentials)
            if not sub_ids:
                return _error_json(
                    "No Azure subscription is configured for this user."
                )

            try:
                cred = get_azure_credentials(credentials)
            except AzureCredentialsMissingError as exc:
                return _error_json(str(exc))

            total, currency = await asyncio.to_thread(
                _forecast_sync, cred, sub_ids, forecast_days
            )

            now = datetime.now(timezone.utc)
            result = CostForecastResponse(
                forecast_cost=round(total, 2),
                currency=currency,
                forecast_start=now.strftime("%Y-%m-%d"),
                forecast_end=(now + timedelta(days=forecast_days)).strftime("%Y-%m-%d"),
                confidence_level=confidence_level,
            )
            return result.model_dump_json()

        except Exception as exc:
            logger.exception("get_azure_cost_forecast failed")
            return _error_json(str(exc))


# ──────────────────────────────────────────────────────────────────────────────
# Sync helpers (invoked from threadpools — Azure SDK is sync-only).
# ──────────────────────────────────────────────────────────────────────────────

def _parse_date(value: str) -> date:
    return datetime.strptime(value, "%Y-%m-%d").date()


def _parse_usage_date(value: Any) -> date | None:
    """Parse Azure Cost Management UsageDate (int YYYYMMDD, str, or datetime)."""
    if value is None:
        return None
    if isinstance(value, int):
        s = str(value)
        if len(s) == 8:
            try:
                return date(int(s[0:4]), int(s[4:6]), int(s[6:8]))
            except ValueError:
                return None
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    if isinstance(value, str):
        for fmt in ("%Y-%m-%d", "%Y%m%d"):
            try:
                return datetime.strptime(value, fmt).date()
            except ValueError:
                continue
        try:
            return datetime.fromisoformat(value.replace("Z", "+00:00")).date()
        except ValueError:
            return None
    return None


def _fetch_pricing_pages_sync(params: dict[str, str]) -> list[PriceItem]:
    """Page through the Azure Retail Prices API synchronously (runs in a thread)."""
    items: list[PriceItem] = []
    next_url: str | None = _PRICING_API_URL

    while next_url and len(items) < _PRICING_MAX_RESULTS:
        if next_url == _PRICING_API_URL:
            resp = requests.get(next_url, params=params, timeout=15)
        else:
            resp = requests.get(next_url, timeout=15)
        resp.raise_for_status()
        data = resp.json()

        for raw_item in data.get("Items", []):
            items.append(_map_api_item(raw_item))
            if len(items) >= _PRICING_MAX_RESULTS:
                break

        next_url = data.get("NextPageLink")
    return items


def _list_vms_sync(
    cred,
    sub_ids: list[str],
    resource_group: str | None,
    status_filter: str | None,
) -> list[AzureVM]:
    from azure.mgmt.compute import ComputeManagementClient

    def _fetch_one(sub_id: str) -> list[AzureVM]:
        out: list[AzureVM] = []
        try:
            client = ComputeManagementClient(cred, sub_id)
            vms = list(client.virtual_machines.list_all())
        except Exception as exc:
            logger.warning(f"list VMs failed for sub {sub_id}: {exc}")
            return out

        for vm in vms:
            rg = _resource_group(vm.id)
            if resource_group and rg.lower() != resource_group.lower():
                continue

            state = "unknown"
            try:
                iv = client.virtual_machines.instance_view(rg, vm.name)
                state = _power_state(iv)
            except Exception as exc:
                logger.debug(f"instance_view failed vm={vm.name}: {exc}")

            if status_filter and state.lower() != status_filter.lower():
                continue

            size = getattr(getattr(vm, "hardware_profile", None), "vm_size", None) or "unknown"
            os_disk = getattr(getattr(vm, "storage_profile", None), "os_disk", None)
            os_type_raw = getattr(os_disk, "os_type", None) if os_disk else None
            os_type = str(os_type_raw) if os_type_raw else "Linux"

            out.append(AzureVM(
                vm_name=vm.name,
                vm_size=size,
                location=(vm.location or "").lower(),
                status=state,
                resource_group=rg,
                os_type=os_type,
                subscription_id=sub_id,
            ))
        return out

    merged: list[AzureVM] = []
    with ThreadPoolExecutor(max_workers=min(_MAX_SUB_WORKERS, max(len(sub_ids), 1))) as pool:
        for fut in as_completed({pool.submit(_fetch_one, sid): sid for sid in sub_ids}):
            try:
                merged.extend(fut.result())
            except Exception:
                logger.exception("subscription fan-out failed")
    return merged


def _query_costs_sync(
    cred,
    sub_ids: list[str],
    start: date,
    end: date,
    dimension: str | None,
) -> tuple[list[BillingEntry], float, str]:
    """Query actual costs from Cost Management.

    `dimension` is the Azure Cost Management grouping dimension name
    (e.g. "ServiceName", "ResourceId", "ResourceGroupName", "ResourceLocation")
    or None for no grouping (daily totals).
    """
    from azure.mgmt.costmanagement import CostManagementClient
    from azure.mgmt.costmanagement.models import (
        QueryAggregation,
        QueryDataset,
        QueryDatasetConfiguration,
        QueryDefinition,
        QueryGrouping,
        QueryTimePeriod,
        TimeframeType,
    )

    entries: list[BillingEntry] = []
    total = 0.0
    currency = "USD"

    grouping = [QueryGrouping(type="Dimension", name=dimension)] if dimension else []
    # When the caller grouped by a dimension we want one row per dimension value
    # for the whole window (granularity=None). Without a grouping we fall back
    # to daily totals so the LLM still sees a usable time series.
    granularity = "None" if dimension else "Daily"

    for sub_id in sub_ids:
        scope = f"/subscriptions/{sub_id}"
        query = QueryDefinition(
            type="ActualCost",
            timeframe=TimeframeType.CUSTOM,
            time_period=QueryTimePeriod(
                from_property=datetime.combine(start, datetime.min.time(), tzinfo=timezone.utc),
                to=datetime.combine(end, datetime.max.time(), tzinfo=timezone.utc),
            ),
            dataset=QueryDataset(
                granularity=granularity,
                aggregation={
                    "totalCost": QueryAggregation(
                        name="CostInBillingCurrency",
                        function="Sum"
                    )
                },
                grouping=grouping or None,
            ),
        )
        try:
            client = CostManagementClient(cred)
            resp = client.query.usage(scope=scope, parameters=query)
        except Exception as exc:
            logger.warning(f"cost query failed sub={sub_id}: {exc}")
            continue

        cols = [c.name for c in (resp.columns or [])]

        def _idx(name: str) -> int:
            try:
                return cols.index(name)
            except ValueError:
                return -1

        i_cost = (
            _idx("CostInBillingCurrency")
            if _idx("CostInBillingCurrency") >= 0
            else _idx("PreTaxCost")
        )
        # The grouping dimension comes back as its own column in `cols`.
        i_dim = _idx(dimension) if dimension else -1
        i_currency = _idx("Currency")
        i_usage_date = _idx("UsageDate")

        for row in (resp.rows or []):
            amount = float(row[i_cost]) if i_cost >= 0 else 0.0
            if amount <= 0:
                continue
            total += amount

            if i_dim >= 0 and row[i_dim] is not None:
                group_key = str(row[i_dim])
            elif dimension:
                group_key = f"(unknown {dimension})"
            else:
                group_key = "All Services"

            if i_currency >= 0 and row[i_currency]:
                currency = row[i_currency]

            # When granularity="Daily" we must stamp each entry with its own
            # UsageDate; otherwise the LLM sees every daily row tagged with the
            # full-window range and cannot reason about daily trends.
            if i_usage_date >= 0:
                row_date = _parse_usage_date(row[i_usage_date]) or start
                row_start = row_date.isoformat()
                row_end = row_date.isoformat()
            else:
                row_start = start.isoformat()
                row_end = end.isoformat()

            entries.append(BillingEntry(
                service=group_key,
                cost=round(amount, 2),
                currency=currency,
                start_date=row_start,
                end_date=row_end,
            ))

    return entries, total, currency


def _forecast_sync(
    cred,
    sub_ids: list[str],
    forecast_days: int,
) -> tuple[float, str]:
    """Sum forecasted spend across subs; fall back to last-30-day extrapolation."""
    from azure.mgmt.costmanagement import CostManagementClient
    from azure.mgmt.costmanagement.models import (
        ForecastDataset,
        ForecastDefinition,
        ForecastTimePeriod,
        ForecastTimeframeType,
    )

    total = 0.0
    currency = "USD"

    now = datetime.now(timezone.utc)
    horizon_end = now + timedelta(days=forecast_days)

    for sub_id in sub_ids:
        scope = f"/subscriptions/{sub_id}"
        forecast_req = ForecastDefinition(
            type="ActualCost",
            timeframe=ForecastTimeframeType.CUSTOM,
            time_period=ForecastTimePeriod(
                from_property=now,
                to=horizon_end,
            ),
            dataset=ForecastDataset(granularity="Daily"),
            include_actual_cost=False,
            include_fresh_partial_cost=False,
        )
        try:
            client = CostManagementClient(cred)
            resp = client.forecast.usage(scope=scope, parameters=forecast_req)
        except Exception as exc:
            logger.warning(f"forecast call failed sub={sub_id}, falling back: {exc}")
            total += _linear_fallback(cred, sub_id, forecast_days)
            continue

        cols = [c.name for c in (resp.columns or [])]
        try:
            i_cost = cols.index("PreTaxCost")
        except ValueError:
            try:
                i_cost = cols.index("Cost")
            except ValueError:
                i_cost = -1
        try:
            i_curr = cols.index("Currency")
        except ValueError:
            i_curr = -1

        for row in (resp.rows or []):
            if i_cost >= 0:
                total += float(row[i_cost] or 0)
            if i_curr >= 0 and row[i_curr]:
                currency = row[i_curr]

    return total, currency


def _locate_vm_sync(
    cred,
    sub_ids: list[str],
    vm_name: str,
    resource_group_hint: str | None,
) -> tuple[str, str, Any] | None:
    """Return (subscription_id, resource_group, vm_object) for the first match.

    If `resource_group_hint` is provided we do a targeted get() in each sub;
    otherwise we list_all() and scan. Returns None if not found anywhere.
    """
    from azure.mgmt.compute import ComputeManagementClient

    for sub_id in sub_ids:
        try:
            client = ComputeManagementClient(cred, sub_id)
        except Exception as exc:
            logger.warning(f"compute client init failed sub={sub_id}: {exc}")
            continue

        if resource_group_hint:
            try:
                vm = client.virtual_machines.get(resource_group_hint, vm_name)
                return sub_id, resource_group_hint, vm
            except Exception as exc:
                logger.debug(
                    f"vm get failed sub={sub_id} rg={resource_group_hint} "
                    f"vm={vm_name}: {exc}"
                )
                continue

        try:
            for vm in client.virtual_machines.list_all():
                if (vm.name or "").lower() == vm_name.lower():
                    return sub_id, _resource_group(vm.id), vm
        except Exception as exc:
            logger.warning(f"list_all vms failed sub={sub_id}: {exc}")
            continue

    return None


def _vm_metrics_sync(
    cred,
    sub_ids: list[str],
    vm_name: str,
    resource_group_hint: str | None,
    metric_names: list[str],
    minutes_back: int,
    aggregation: str,
    interval: str,
) -> VMMetricsResponse | None:
    from azure.mgmt.monitor import MonitorManagementClient

    located = _locate_vm_sync(cred, sub_ids, vm_name, resource_group_hint)
    if not located:
        return None
    sub_id, rg, vm = located
    arm_id = vm.id

    end = datetime.now(timezone.utc)
    start = end - timedelta(minutes=max(int(minutes_back), 1))
    timespan = f"{start.isoformat()}/{end.isoformat()}"

    try:
        monitor = MonitorManagementClient(cred, sub_id)
    except Exception as exc:
        logger.warning(f"monitor client init failed sub={sub_id}: {exc}")
        return VMMetricsResponse(
            vm_name=vm.name or vm_name,
            resource_group=rg,
            subscription_id=sub_id,
            resource_id=arm_id,
            start_time=start.isoformat(),
            end_time=end.isoformat(),
            interval=interval,
            series=[],
        )

    try:
        resp = monitor.metrics.list(
            resource_uri=arm_id,
            timespan=timespan,
            interval=interval,
            metricnames=",".join(metric_names),
            aggregation=aggregation,
        )
    except Exception as exc:
        logger.warning(
            f"metrics.list failed sub={sub_id} vm={vm_name}: {exc}"
        )
        return VMMetricsResponse(
            vm_name=vm.name or vm_name,
            resource_group=rg,
            subscription_id=sub_id,
            resource_id=arm_id,
            start_time=start.isoformat(),
            end_time=end.isoformat(),
            interval=interval,
            series=[],
        )

    series_out: list[MetricSeries] = []
    agg_attr = aggregation.lower()  # 'average' | 'maximum' | 'minimum' | 'total' | 'count'

    for metric in (resp.value or []):
        api_name = getattr(getattr(metric, "name", None), "value", None) or ""
        unit = str(getattr(metric, "unit", "")) or "Count"
        points: list[MetricPoint] = []
        for ts_obj in (getattr(metric, "timeseries", None) or []):
            for pt in (getattr(ts_obj, "data", None) or []):
                ts = getattr(pt, "time_stamp", None)
                val = getattr(pt, agg_attr, None)
                if ts is None or val is None:
                    continue
                ts_iso = ts.isoformat() if hasattr(ts, "isoformat") else str(ts)
                try:
                    points.append(MetricPoint(timestamp=ts_iso, value=float(val)))
                except (TypeError, ValueError):
                    continue
        series_out.append(MetricSeries(
            metric_name=api_name or "(unknown)",
            unit=unit,
            aggregation=aggregation,
            points=points,
        ))

    return VMMetricsResponse(
        vm_name=vm.name or vm_name,
        resource_group=rg,
        subscription_id=sub_id,
        resource_id=arm_id,
        start_time=start.isoformat(),
        end_time=end.isoformat(),
        interval=interval,
        series=series_out,
    )


def _linear_fallback(cred, sub_id: str, forecast_days: int) -> float:
    """Extrapolate forecast from actuals over the last 30 days."""
    from azure.mgmt.costmanagement import CostManagementClient
    from azure.mgmt.costmanagement.models import (
        QueryAggregation,
        QueryDataset,
        QueryDatasetConfiguration,
        QueryDefinition,
        QueryTimePeriod,
        TimeframeType,
    )

    end = datetime.now(timezone.utc)
    start = end - timedelta(days=30)
    scope = f"/subscriptions/{sub_id}"
    query = QueryDefinition(
        type="ActualCost",
        timeframe=TimeframeType.CUSTOM,
        time_period=QueryTimePeriod(from_property=start, to=end),
        dataset=QueryDataset(
            granularity="None",
            configuration=QueryDatasetConfiguration(columns=["Cost"]),
            aggregation={"totalCost": QueryAggregation(name="Cost", function="Sum")},
        ),
    )
    try:
        client = CostManagementClient(cred)
        resp = client.query.usage(scope=scope, parameters=query)
    except Exception as exc:
        logger.warning(f"fallback cost query failed sub={sub_id}: {exc}")
        return 0.0

    cols = [c.name for c in (resp.columns or [])]
    try:
        i_cost = cols.index("PreTaxCost")
    except ValueError:
        try:
            i_cost = cols.index("Cost")
        except ValueError:
            return 0.0

    last_30 = sum(float(row[i_cost] or 0) for row in (resp.rows or []))
    if last_30 <= 0:
        return 0.0
    return (last_30 / 30.0) * forecast_days
