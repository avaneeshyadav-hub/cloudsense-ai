"""azure_provider_tables

Revision ID: b2d9f3c8a157
Revises: a1c8e4b92d71
Create Date: 2026-04-22 17:00:00.000000

Adds Azure provider detail tables mirroring the AWS and GCP detail tables, so
the CloudProvider collector can persist granular per-cost / per-metric /
per-alert metadata collected from the Azure Management SDKs.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "b2d9f3c8a157"
down_revision: Union[str, None] = "a1c8e4b92d71"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "azure_cost_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "cloud_cost_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cloud_costs.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("vm_size", sa.String(80), nullable=True),
        sa.Column("meter_category", sa.String(100), nullable=True),
        sa.Column("meter_subcategory", sa.String(100), nullable=True),
        sa.Column("subscription_id", sa.String(50), nullable=True),
        sa.Column("resource_group", sa.String(200), nullable=True),
    )
    op.create_index(
        "ix_azure_cost_details_vm_size",
        "azure_cost_details",
        ["vm_size"],
    )

    op.create_table(
        "azure_metric_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "cloud_metric_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cloud_metrics.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("metric_namespace", sa.String(200), nullable=False),
        sa.Column("resource_uri", sa.String(500), nullable=True),
        sa.Column("dimensions", postgresql.JSONB, nullable=True),
        sa.Column("period", sa.Integer, nullable=False),
        sa.Column("aggregation", sa.String(40), nullable=False),
    )

    op.create_table(
        "azure_alert_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "cloud_alert_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("cloud_alerts.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("rule_id", sa.String(500), nullable=False),
        sa.Column("enabled", sa.Boolean, nullable=False, server_default=sa.text("true")),
        sa.Column("metric_namespace", sa.String(200), nullable=True),
        sa.Column("metric_name", sa.String(100), nullable=True),
        sa.Column("operator", sa.String(40), nullable=True),
        sa.Column("threshold", sa.Float, nullable=True),
        sa.Column("severity", sa.Integer, nullable=True),
        sa.Column("scopes", postgresql.JSONB, nullable=True),
        sa.Column("description", sa.Text, nullable=True),
    )


def downgrade() -> None:
    op.drop_table("azure_alert_details")
    op.drop_table("azure_metric_details")
    op.drop_index("ix_azure_cost_details_vm_size", table_name="azure_cost_details")
    op.drop_table("azure_cost_details")
