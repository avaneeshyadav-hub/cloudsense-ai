import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base


class RefreshLog(Base):
    __tablename__ = "refresh_logs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), index=True)
    configuration_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("cloud_configurations.id", ondelete="CASCADE"))
    provider: Mapped[str] = mapped_column(String(20), default="aws")
    status: Mapped[str] = mapped_column(String(20), default="pending")
    regions_queried: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    resources_found: Mapped[int | None] = mapped_column(Integer, nullable=True)
    metrics_collected: Mapped[int | None] = mapped_column(Integer, nullable=True)
    alerts_found: Mapped[int | None] = mapped_column(Integer, nullable=True)
    cost_records: Mapped[int | None] = mapped_column(Integer, nullable=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    error_message: Mapped[str | None] = mapped_column(Text, nullable=True)
