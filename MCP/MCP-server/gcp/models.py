"""Pydantic response models for GCP MCP tools."""

from typing import Any
from pydantic import BaseModel


class AttachedDisk(BaseModel):
    index: int
    boot: bool
    disk_size_gb: str | None = None
    disk_type: str = "PERSISTENT"
    mode: str = "READ_WRITE"
    interface: str = "SCSI"
    auto_delete: bool = True


class ComputeInstance(BaseModel):
    instance_name: str
    instance_id: str
    machine_type: str
    status: str
    zone: str
    network_ip: str | None = None
    external_ip: str | None = None
    creation_timestamp: str | None = None
    last_start_timestamp: str | None = None
    last_stop_timestamp: str | None = None
    cpu_platform: str | None = None
    preemptible: bool = False
    provisioning_model: str = "STANDARD"
    on_host_maintenance: str | None = None
    tags: list[str] = []
    disks: list[AttachedDisk] = []
    service_account: str | None = None
    self_link: str | None = None
    labels: dict[str, str] = {}


class ListComputeInstancesResponse(BaseModel):
    instances: list[ComputeInstance]
    count: int
    project_id: str


class BillingEntry(BaseModel):
    service: str
    cost: float
    budget_amount: float
    utilization_pct: float | None = None
    data_source: str
    currency: str
    start_date: str
    end_date: str


class BillingDataResponse(BaseModel):
    entries: list[BillingEntry]
    total_cost: float
    currency: str
    period_start: str
    period_end: str
    project_id: str
    data_source: str


class MonitoringDataPoint(BaseModel):
    timestamp: str
    value: float


class MonitoringTimeSeries(BaseModel):
    metric_type: str
    metric_labels: dict[str, str]
    resource_type: str
    resource_labels: dict[str, str]
    metric_kind: str | None = None
    value_type: str | None = None
    unit: str | None = None
    points: list[MonitoringDataPoint]


class MonitoringMetricResponse(BaseModel):
    metric_type: str
    resource_type: str
    time_series: list[MonitoringTimeSeries]
    series_count: int
    total_points: int


class CostForecastResponse(BaseModel):
    forecast_cost: float
    forecast_low: float
    forecast_high: float
    daily_rate: float
    currency: str
    forecast_start: str
    forecast_end: str
    confidence_level: int
    data_source: str


class BillingAnomaly(BaseModel):
    service: str
    expected_cost: float
    actual_cost: float
    deviation_pct: float
    budget_utilization_pct: float
    date: str
    severity: str


class BillingAnomaliesResponse(BaseModel):
    anomalies: list[BillingAnomaly]
    count: int
    project_id: str
    data_source: str
