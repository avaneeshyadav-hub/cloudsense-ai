import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base


class ComputeResource(Base):
    __tablename__ = "compute_resources"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cloud_resource_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("cloud_resources.id", ondelete="CASCADE"), unique=True
    )
    instance_type: Mapped[str] = mapped_column(String(50))
    availability_zone: Mapped[str | None] = mapped_column(String(50), nullable=True)
    launch_time: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    platform: Mapped[str] = mapped_column(String(30), default="linux")
    vpc_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    subnet_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    public_ip: Mapped[str | None] = mapped_column(String(50), nullable=True)
    private_ip: Mapped[str | None] = mapped_column(String(50), nullable=True)
    image_id: Mapped[str | None] = mapped_column(String(100), nullable=True)
    key_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    tags: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    properties: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    cloud_resource: Mapped["CloudResource"] = relationship(back_populates="compute_detail")
