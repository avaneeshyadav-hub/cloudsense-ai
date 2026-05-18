import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AzureCostDetail(Base):
    __tablename__ = "azure_cost_details"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_cost_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_costs.id", ondelete="CASCADE"), unique=True
    )
    vm_size: Mapped[str | None] = mapped_column(String(80), nullable=True)
    meter_category: Mapped[str | None] = mapped_column(String(100), nullable=True)
    meter_subcategory: Mapped[str | None] = mapped_column(String(100), nullable=True)
    subscription_id: Mapped[str | None] = mapped_column(String(50), nullable=True)
    resource_group: Mapped[str | None] = mapped_column(String(200), nullable=True)

    cloud_cost: Mapped["CloudCost"] = relationship(back_populates="azure_detail")
