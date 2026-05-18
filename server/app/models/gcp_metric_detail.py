import uuid

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class GCPMetricDetail(Base):
    __tablename__ = "gcp_metric_details"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_metric_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_metrics.id", ondelete="CASCADE"), unique=True
    )
    metric_type: Mapped[str] = mapped_column(String(200))
    resource_labels: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    period: Mapped[int] = mapped_column(Integer)
    aligner: Mapped[str] = mapped_column(String(40))

    cloud_metric: Mapped["CloudMetric"] = relationship(back_populates="gcp_detail")
