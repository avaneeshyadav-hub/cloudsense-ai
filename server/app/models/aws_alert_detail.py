import uuid

from sqlalchemy import Float, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AWSAlertDetail(Base):
    __tablename__ = "aws_alert_details"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_alert_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_alerts.id", ondelete="CASCADE"), unique=True
    )
    alarm_arn: Mapped[str] = mapped_column(String(255))
    metric_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    namespace: Mapped[str | None] = mapped_column(String(100), nullable=True)
    comparison: Mapped[str | None] = mapped_column(String(50), nullable=True)
    threshold: Mapped[float | None] = mapped_column(Float, nullable=True)
    dimensions: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    state_reason: Mapped[str | None] = mapped_column(Text, nullable=True)

    cloud_alert: Mapped["CloudAlert"] = relationship(back_populates="aws_detail")
