"""
Dashboard-related Pydantic models.

Defines query parameter schema and response models for the /dashboard endpoint.
"""

from pydantic import BaseModel


class MetricItem(BaseModel):
    id: str
    title: str
    value: str
    change: str
    changeType: str
    icon: str


class BillingEntry(BaseModel):
    month: str
    cost: int | float


class CostByServiceEntry(BaseModel):
    name: str
    value: int | float
    color: str


class UtilizationEntry(BaseModel):
    day: str
    cpu: int
    memory: int
    network: int


class ResourceRow(BaseModel):
    resource: str
    running: int
    stopped: int
    utilization: int
    cost: str


class DashboardResponse(BaseModel):
    metrics: list[MetricItem]
    billingTrend: list[BillingEntry]
    costByService: list[CostByServiceEntry]
    utilizationTrend: list[UtilizationEntry]
    resourceUtilization: list[ResourceRow]
    lastRefreshed: str | None = None
    syncStatus: str = "idle"
