import uuid

from sqlalchemy import ForeignKey, String
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AWSCostDetail(Base):
    __tablename__ = "aws_cost_details"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_cost_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_costs.id", ondelete="CASCADE"), unique=True
    )
    instance_type: Mapped[str | None] = mapped_column(String(50), nullable=True)
    usage_type: Mapped[str | None] = mapped_column(String(100), nullable=True)
    linked_account_id: Mapped[str | None] = mapped_column(String(50), nullable=True)

    cloud_cost: Mapped["CloudCost"] = relationship(back_populates="aws_detail")
