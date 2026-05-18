import uuid

from sqlalchemy import Boolean, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class GCPAlertDetail(Base):
    __tablename__ = "gcp_alert_details"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_alert_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_alerts.id", ondelete="CASCADE"), unique=True
    )
    policy_name: Mapped[str] = mapped_column(String(300))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    combiner: Mapped[str | None] = mapped_column(String(20), nullable=True)
    conditions: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    documentation: Mapped[str | None] = mapped_column(Text, nullable=True)

    cloud_alert: Mapped["CloudAlert"] = relationship(back_populates="gcp_detail")
