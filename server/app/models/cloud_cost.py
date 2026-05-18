import uuid
from datetime import date, datetime

from sqlalchemy import Date, DateTime, ForeignKey, Index, Numeric, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CloudCost(Base):
    __tablename__ = "cloud_costs"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", "service_name", "region", "period_date", name="uq_cloud_cost"),
        Index("ix_cloud_cost_period", "user_id", "provider", "period_date"),
        Index("ix_cloud_cost_region", "user_id", "region"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    configuration_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cloud_configurations.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))
    service_name: Mapped[str] = mapped_column(String(100))
    resource_type: Mapped[str | None] = mapped_column(String(30), nullable=True)
    region: Mapped[str | None] = mapped_column(String(50), nullable=True)
    amount: Mapped[float] = mapped_column(Numeric(12, 4))
    currency: Mapped[str] = mapped_column(String(10), default="USD")
    period_date: Mapped[date] = mapped_column(Date)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    aws_detail: Mapped["AWSCostDetail | None"] = relationship(
        "AWSCostDetail", back_populates="cloud_cost", cascade="all, delete-orphan", uselist=False
    )
    gcp_detail: Mapped["GCPCostDetail | None"] = relationship(
        "GCPCostDetail", back_populates="cloud_cost", cascade="all, delete-orphan", uselist=False
    )
    azure_detail: Mapped["AzureCostDetail | None"] = relationship(
        "AzureCostDetail", back_populates="cloud_cost", cascade="all, delete-orphan", uselist=False
    )
