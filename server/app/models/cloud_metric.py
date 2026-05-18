import uuid
from datetime import datetime

from sqlalchemy import DateTime, Float, ForeignKey, Index, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CloudMetric(Base):
    __tablename__ = "cloud_metrics"
    __table_args__ = (
        UniqueConstraint("user_id", "resource_id", "metric_name", "timestamp", name="uq_cloud_metric"),
        Index("ix_cloud_metric_resource", "user_id", "resource_id", "metric_name", "timestamp"),
        Index("ix_cloud_metric_provider", "user_id", "provider", "timestamp"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    configuration_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cloud_configurations.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))
    resource_id: Mapped[str] = mapped_column(String(100))
    resource_type: Mapped[str] = mapped_column(String(30))
    region: Mapped[str] = mapped_column(String(50))
    metric_name: Mapped[str] = mapped_column(String(50))
    metric_value: Mapped[float] = mapped_column(Float)
    metric_unit: Mapped[str] = mapped_column(String(20))
    timestamp: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    aws_detail: Mapped["AWSMetricDetail | None"] = relationship(
        "AWSMetricDetail", back_populates="cloud_metric", cascade="all, delete-orphan", uselist=False
    )
    gcp_detail: Mapped["GCPMetricDetail | None"] = relationship(
        "GCPMetricDetail", back_populates="cloud_metric", cascade="all, delete-orphan", uselist=False
    )
    azure_detail: Mapped["AzureMetricDetail | None"] = relationship(
        "AzureMetricDetail", back_populates="cloud_metric", cascade="all, delete-orphan", uselist=False
    )
