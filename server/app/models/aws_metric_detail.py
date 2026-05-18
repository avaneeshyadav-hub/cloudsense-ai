import uuid

from sqlalchemy import ForeignKey, Integer, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class AWSMetricDetail(Base):
    __tablename__ = "aws_metric_details"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_metric_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_metrics.id", ondelete="CASCADE"), unique=True
    )
    namespace: Mapped[str] = mapped_column(String(100))
    dimensions: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    period: Mapped[int] = mapped_column(Integer)
    stat: Mapped[str] = mapped_column(String(20))

    cloud_metric: Mapped["CloudMetric"] = relationship(back_populates="aws_detail")
