from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class CollectionResult:
    """Container for data returned by a provider's collect_* methods."""
    base_records: list[dict] = field(default_factory=list)
    detail_records: list[dict] = field(default_factory=list)


class CloudProvider(ABC):
    """Abstract interface that every cloud provider must implement."""

    @abstractmethod
    async def discover_regions(self, credentials: dict) -> list[str]:
        """Return the list of enabled/available regions for this provider."""

    @abstractmethod
    async def collect_resources(
        self, credentials: dict, regions: list[str] | None = None
    ) -> CollectionResult:
        """Discover compute resources across regions.

        base_records  → rows for cloud_resources
        detail_records → rows for compute_resources (or other typed detail)
        """

    @abstractmethod
    async def collect_costs(
        self, credentials: dict, days: int = 90
    ) -> CollectionResult:
        """Fetch billing/cost data.

        base_records  → rows for cloud_costs
        detail_records → rows for the provider cost detail table
        """

    @abstractmethod
    async def collect_metrics(
        self,
        credentials: dict,
        resource_ids_by_region: dict[str, list[str]],
        days: int = 7,
    ) -> CollectionResult:
        """Fetch time-series metrics for the given resources.

        base_records  → rows for cloud_metrics
        detail_records → rows for the provider metric detail table
        """

    @abstractmethod
    async def collect_alerts(
        self, credentials: dict, regions: list[str]
    ) -> CollectionResult:
        """Fetch active alarms/alerts across regions.

        base_records  → rows for cloud_alerts
        detail_records → rows for the provider alert detail table
        """
