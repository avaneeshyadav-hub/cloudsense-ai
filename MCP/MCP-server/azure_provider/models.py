"""Pydantic models for Azure MCP tools responses."""

from __future__ import annotations

from pydantic import BaseModel


# ── Pricing ───────────────────────────────────────────────────────────────────

class SavingsPlanPrice(BaseModel):
    term: str | None = None
    unit_price: float = 0.0
    retail_price: float = 0.0


class PriceItem(BaseModel):
    arm_sku_name: str | None = None
    sku_name: str | None = None
    product_name: str | None = None
    service_name: str | None = None
    service_family: str | None = None
    region: str | None = None
    location: str | None = None
    retail_price: float = 0.0
    unit_price: float = 0.0
    currency_code: str | None = None
    unit_of_measure: str | None = None
    price_type: str | None = None
    reservation_term: str | None = None
    effective_start_date: str | None = None
    meter_name: str | None = None
    meter_id: str | None = None
    is_primary_meter_region: bool = False
    savings_plan: list[SavingsPlanPrice] | None = None


class PricingResponse(BaseModel):
    items: list[PriceItem]
    count: int
    currency: str


# ── Virtual Machines ──────────────────────────────────────────────────────────

class AzureVM(BaseModel):
    vm_name: str
    vm_size: str
    location: str
    status: str
    resource_group: str
    os_type: str
    subscription_id: str


class ListAzureVMsResponse(BaseModel):
    vms: list[AzureVM]
    count: int
    # Kept for backwards compatibility: the first subscription scanned.
    # Individual VMs already carry their own `subscription_id`.
    subscription_id: str
    # Full set of subscription IDs the request fanned out across.
    subscription_ids: list[str] = []


# ── Billing ───────────────────────────────────────────────────────────────────

class BillingEntry(BaseModel):
    # `service` carries whichever dimension the caller grouped by — service name,
    # ARM resource id, resource group name, or location. The top-level
    # BillingDataResponse.group_by tells the LLM which one is in this field.
    service: str
    cost: float
    currency: str
    start_date: str
    end_date: str


class BillingDataResponse(BaseModel):
    entries: list[BillingEntry]
    total_cost: float
    currency: str
    period_start: str
    period_end: str
    subscription_id: str
    group_by: str = "service"


# ── Cost Forecast ─────────────────────────────────────────────────────────────

class CostForecastResponse(BaseModel):
    forecast_cost: float
    currency: str
    forecast_start: str
    forecast_end: str
    confidence_level: int


# ── VM Metrics (Azure Monitor) ────────────────────────────────────────────────

class MetricPoint(BaseModel):
    timestamp: str
    value: float


class MetricSeries(BaseModel):
    metric_name: str
    unit: str
    aggregation: str
    points: list[MetricPoint]


class VMMetricsResponse(BaseModel):
    vm_name: str
    resource_group: str
    subscription_id: str
    resource_id: str
    start_time: str
    end_time: str
    interval: str
    series: list[MetricSeries]


