import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class CloudAlert(Base):
    __tablename__ = "cloud_alerts"
    __table_args__ = (
        UniqueConstraint("user_id", "provider", "alert_id", name="uq_cloud_alert"),
        Index("ix_cloud_alert_state", "user_id", "state"),
        Index("ix_cloud_alert_provider_region", "user_id", "provider", "region"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"))
    configuration_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cloud_configurations.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20))
    alert_id: Mapped[str] = mapped_column(String(255))
    name: Mapped[str] = mapped_column(String(255))
    state: Mapped[str] = mapped_column(String(30))
    severity: Mapped[str] = mapped_column(String(20))
    message: Mapped[str | None] = mapped_column(Text, nullable=True)
    region: Mapped[str] = mapped_column(String(50))
    is_resolved: Mapped[bool] = mapped_column(Boolean, default=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    aws_detail: Mapped["AWSAlertDetail | None"] = relationship(
        "AWSAlertDetail", back_populates="cloud_alert", cascade="all, delete-orphan", uselist=False
    )
    gcp_detail: Mapped["GCPAlertDetail | None"] = relationship(
        "GCPAlertDetail", back_populates="cloud_alert", cascade="all, delete-orphan", uselist=False
    )
    azure_detail: Mapped["AzureAlertDetail | None"] = relationship(
        "AzureAlertDetail", back_populates="cloud_alert", cascade="all, delete-orphan", uselist=False
    )
