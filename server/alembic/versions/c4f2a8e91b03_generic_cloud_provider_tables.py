"""generic_cloud_provider_tables

Revision ID: c4f2a8e91b03
Revises: b83fb41371db
Create Date: 2026-04-15 12:00:00.000000

Drop old service-specific tables (billing_records, resource_snapshots,
utilization_metrics, alerts) and create new generic provider-agnostic
base tables + typed/provider detail tables.  Also adds new columns to
refresh_logs.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "c4f2a8e91b03"
down_revision: Union[str, Sequence[str], None] = "b83fb41371db"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # --- Drop old tables ---
    op.drop_table("utilization_metrics")
    op.drop_table("alerts")
    op.drop_table("billing_records")
    op.drop_table("resource_snapshots")

    # --- cloud_resources (base) ---
    op.create_table(
        "cloud_resources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("resource_type", sa.String(30), nullable=False),
        sa.Column("resource_id", sa.String(100), nullable=False),
        sa.Column("name", sa.String(255), nullable=True),
        sa.Column("region", sa.String(50), nullable=False),
        sa.Column("state", sa.String(30), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("user_id", "provider", "resource_id", name="uq_cloud_resource"),
    )
    op.create_index("ix_cloud_resource_provider_type", "cloud_resources", ["user_id", "provider", "resource_type"])
    op.create_index("ix_cloud_resource_region", "cloud_resources", ["user_id", "region"])

    # --- compute_resources (typed detail) ---
    op.create_table(
        "compute_resources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("cloud_resource_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_resources.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("instance_type", sa.String(50), nullable=False),
        sa.Column("availability_zone", sa.String(50), nullable=True),
        sa.Column("launch_time", sa.DateTime(timezone=True), nullable=True),
        sa.Column("platform", sa.String(30), nullable=False, server_default="linux"),
        sa.Column("vpc_id", sa.String(100), nullable=True),
        sa.Column("subnet_id", sa.String(100), nullable=True),
        sa.Column("public_ip", sa.String(50), nullable=True),
        sa.Column("private_ip", sa.String(50), nullable=True),
        sa.Column("image_id", sa.String(100), nullable=True),
        sa.Column("key_name", sa.String(100), nullable=True),
        sa.Column("tags", postgresql.JSONB, nullable=True),
        sa.Column("properties", postgresql.JSONB, nullable=True),
    )

    # --- cloud_costs (base) ---
    op.create_table(
        "cloud_costs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("service_name", sa.String(100), nullable=False),
        sa.Column("resource_type", sa.String(30), nullable=True),
        sa.Column("region", sa.String(50), nullable=True),
        sa.Column("amount", sa.Numeric(12, 4), nullable=False),
        sa.Column("currency", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("period_date", sa.Date, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_cloud_cost_period", "cloud_costs", ["user_id", "provider", "period_date"])
    op.create_index("ix_cloud_cost_region", "cloud_costs", ["user_id", "region"])

    # --- aws_cost_details (provider detail) ---
    op.create_table(
        "aws_cost_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("cloud_cost_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_costs.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("instance_type", sa.String(50), nullable=True),
        sa.Column("usage_type", sa.String(100), nullable=True),
        sa.Column("linked_account_id", sa.String(50), nullable=True),
    )

    # --- cloud_metrics (base) ---
    op.create_table(
        "cloud_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("resource_id", sa.String(100), nullable=False),
        sa.Column("resource_type", sa.String(30), nullable=False),
        sa.Column("region", sa.String(50), nullable=False),
        sa.Column("metric_name", sa.String(50), nullable=False),
        sa.Column("metric_value", sa.Float, nullable=False),
        sa.Column("metric_unit", sa.String(20), nullable=False),
        sa.Column("timestamp", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_cloud_metric_resource", "cloud_metrics", ["user_id", "resource_id", "metric_name", "timestamp"])
    op.create_index("ix_cloud_metric_provider", "cloud_metrics", ["user_id", "provider", "timestamp"])

    # --- aws_metric_details (provider detail) ---
    op.create_table(
        "aws_metric_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("cloud_metric_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_metrics.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("namespace", sa.String(100), nullable=False),
        sa.Column("dimensions", postgresql.JSONB, nullable=True),
        sa.Column("period", sa.Integer, nullable=False),
        sa.Column("stat", sa.String(20), nullable=False),
    )

    # --- cloud_alerts (base) ---
    op.create_table(
        "cloud_alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("provider", sa.String(20), nullable=False),
        sa.Column("alert_id", sa.String(255), nullable=False),
        sa.Column("name", sa.String(255), nullable=False),
        sa.Column("state", sa.String(30), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("message", sa.Text, nullable=True),
        sa.Column("region", sa.String(50), nullable=False),
        sa.Column("is_resolved", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
        sa.UniqueConstraint("user_id", "provider", "alert_id", name="uq_cloud_alert"),
    )
    op.create_index("ix_cloud_alert_state", "cloud_alerts", ["user_id", "state"])
    op.create_index("ix_cloud_alert_provider_region", "cloud_alerts", ["user_id", "provider", "region"])

    # --- aws_alert_details (provider detail) ---
    op.create_table(
        "aws_alert_details",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("cloud_alert_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_alerts.id", ondelete="CASCADE"), nullable=False, unique=True),
        sa.Column("alarm_arn", sa.String(255), nullable=False),
        sa.Column("metric_name", sa.String(100), nullable=True),
        sa.Column("namespace", sa.String(100), nullable=True),
        sa.Column("comparison", sa.String(50), nullable=True),
        sa.Column("threshold", sa.Float, nullable=True),
        sa.Column("dimensions", postgresql.JSONB, nullable=True),
        sa.Column("state_reason", sa.Text, nullable=True),
    )

    # --- Enhance refresh_logs ---
    op.add_column("refresh_logs", sa.Column("provider", sa.String(20), server_default="aws", nullable=False))
    op.add_column("refresh_logs", sa.Column("regions_queried", postgresql.JSONB, nullable=True))
    op.add_column("refresh_logs", sa.Column("resources_found", sa.Integer, nullable=True))
    op.add_column("refresh_logs", sa.Column("metrics_collected", sa.Integer, nullable=True))
    op.add_column("refresh_logs", sa.Column("alerts_found", sa.Integer, nullable=True))
    op.add_column("refresh_logs", sa.Column("cost_records", sa.Integer, nullable=True))


def downgrade() -> None:
    # --- Remove refresh_logs enhancements ---
    op.drop_column("refresh_logs", "cost_records")
    op.drop_column("refresh_logs", "alerts_found")
    op.drop_column("refresh_logs", "metrics_collected")
    op.drop_column("refresh_logs", "resources_found")
    op.drop_column("refresh_logs", "regions_queried")
    op.drop_column("refresh_logs", "provider")

    # --- Drop new tables (detail first, then base) ---
    op.drop_table("aws_alert_details")
    op.drop_table("cloud_alerts")
    op.drop_table("aws_metric_details")
    op.drop_table("cloud_metrics")
    op.drop_table("aws_cost_details")
    op.drop_table("cloud_costs")
    op.drop_table("compute_resources")
    op.drop_table("cloud_resources")

    # --- Recreate old tables ---
    op.create_table(
        "resource_snapshots",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service", sa.String(50), nullable=False),
        sa.Column("region", sa.String(50), nullable=False),
        sa.Column("running_count", sa.Integer, nullable=False),
        sa.Column("stopped_count", sa.Integer, nullable=False),
        sa.Column("utilization_pct", sa.Float, nullable=False),
        sa.Column("cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_resource_user_recorded", "resource_snapshots", ["user_id", "recorded_at"])
    op.create_index("ix_resource_user_svc_region", "resource_snapshots", ["user_id", "service", "region"])

    op.create_table(
        "billing_records",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service", sa.String(50), nullable=False),
        sa.Column("region", sa.String(50), nullable=False),
        sa.Column("cost", sa.Numeric(12, 2), nullable=False),
        sa.Column("currency", sa.String(10), nullable=False, server_default="USD"),
        sa.Column("period_start", sa.Date, nullable=False),
        sa.Column("period_end", sa.Date, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_billing_user_recorded", "billing_records", ["user_id", "recorded_at"])
    op.create_index("ix_billing_user_svc_region", "billing_records", ["user_id", "service", "region"])

    op.create_table(
        "alerts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service", sa.String(50), nullable=False),
        sa.Column("region", sa.String(50), nullable=False),
        sa.Column("severity", sa.String(20), nullable=False),
        sa.Column("message", sa.Text, nullable=False),
        sa.Column("is_resolved", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )

    op.create_table(
        "utilization_metrics",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="CASCADE"), nullable=False),
        sa.Column("configuration_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("cloud_configurations.id", ondelete="CASCADE"), nullable=False),
        sa.Column("service", sa.String(50), nullable=False),
        sa.Column("region", sa.String(50), nullable=False),
        sa.Column("cpu_pct", sa.Float, nullable=False),
        sa.Column("memory_pct", sa.Float, nullable=False),
        sa.Column("network_pct", sa.Float, nullable=False),
        sa.Column("recorded_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False),
    )
    op.create_index("ix_util_user_recorded", "utilization_metrics", ["user_id", "recorded_at"])
    op.create_index("ix_util_user_svc", "utilization_metrics", ["user_id", "service"])
