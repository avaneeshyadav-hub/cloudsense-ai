import uuid

from sqlalchemy import Boolean, ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class GCPCostDetail(Base):
    __tablename__ = "gcp_cost_details"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_cost_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_costs.id", ondelete="CASCADE"), unique=True
    )
    machine_type: Mapped[str | None] = mapped_column(String(80), nullable=True)
    sku_description: Mapped[str | None] = mapped_column(String(200), nullable=True)
    zone: Mapped[str | None] = mapped_column(String(80), nullable=True)
    # Daily cost here is computed as hourly_rate * 24 from a built-in price table.
    # Kept as a separate flag so the UI can mark it as an estimate.
    is_estimated: Mapped[bool] = mapped_column(Boolean, default=True)

    cloud_cost: Mapped["CloudCost"] = relationship(back_populates="gcp_detail")
