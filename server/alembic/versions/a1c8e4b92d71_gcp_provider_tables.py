"""gcp_provider_tables

Revision ID: a1c8e4b92d71
Revises: f7b1d9e5a8c2
Create Date: 2026-04-20 10:00:00.000000

Adds GCP provider detail tables (mirroring the AWS detail tables) and
changes the partial unique index on refresh_logs from per-user to
per-(user, provider) so that AWS and GCP collections can run in
parallel for the same user.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "a1c8e4b92d71"
down_revision: Union[str, None] = "f7b1d9e5a8c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "gcp_cost_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "cloud_cost_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cloud_costs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("machine_type", sa.String(80), nullable=True),
        sa.Column("sku_description", sa.String(200), nullable=True),
        sa.Column("zone", sa.String(80), nullable=True),
        sa.Column("is_estimated", sa.Boolean, nullable=False, server_default=sa.text("true")),
    )

    op.create_table(
        "gcp_metric_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "cloud_metric_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cloud_metrics.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("metric_type", sa.String(200), nullable=False),
        sa.Column("resource_labels", postgresql.JSONB, nullable=True),
        sa.Column("period", sa.Integer, nullable=False),
        sa.Column("aligner", sa.String(40), nullable=False),
    )

    op.create_table(
        "gcp_alert_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "cloud_alert_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cloud_alerts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("policy_name", sa.String(300), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("combiner", sa.String(20), nullable=True),
        sa.Column("conditions", postgresql.JSONB, nullable=True),
        sa.Column("documentation", sa.Text, nullable=True),
    )

    # Rebuild the partial unique index to include provider so AWS + GCP
    # refreshes can run concurrently for the same user.
    op.execute("DROP INDEX IF EXISTS uq_refresh_log_user_inprogress")
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_refresh_log_user_provider_inprogress
        ON refresh_logs (user_id, provider)
        WHERE status = 'in_progress'
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_refresh_log_user_provider_inprogress")
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_refresh_log_user_inprogress
        ON refresh_logs (user_id)
        WHERE status = 'in_progress'
        """
    )
    op.drop_table("gcp_alert_details")
    op.drop_table("gcp_metric_details")
    op.drop_table("gcp_cost_details")
