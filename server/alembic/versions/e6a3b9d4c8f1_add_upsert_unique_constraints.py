"""add_upsert_unique_constraints

Revision ID: e6a3b9d4c8f1
Revises: d5e8f1a2b7c4
Create Date: 2026-04-16 14:00:00.000000

Add unique constraints to cloud_metrics and cloud_costs to enable
ON CONFLICT upsert/append instead of delete-all + reinsert.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "e6a3b9d4c8f1"
down_revision: Union[str, None] = "d5e8f1a2b7c4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Remove duplicate rows before adding constraints.
    # cloud_metrics: keep the row with the latest recorded_at per natural key
    op.execute("""
        DELETE FROM cloud_metrics a USING cloud_metrics b
        WHERE a.id < b.id
          AND a.user_id = b.user_id
          AND a.resource_id = b.resource_id
          AND a.metric_name = b.metric_name
          AND a.timestamp = b.timestamp
    """)
    op.create_unique_constraint(
        "uq_cloud_metric", "cloud_metrics",
        ["user_id", "resource_id", "metric_name", "timestamp"],
    )

    # cloud_costs: keep the row with the latest recorded_at per natural key
    op.execute("""
        DELETE FROM cloud_costs a USING cloud_costs b
        WHERE a.id < b.id
          AND a.user_id = b.user_id
          AND a.provider = b.provider
          AND a.service_name = b.service_name
          AND COALESCE(a.region, '') = COALESCE(b.region, '')
          AND a.period_date = b.period_date
    """)
    op.create_unique_constraint(
        "uq_cloud_cost", "cloud_costs",
        ["user_id", "provider", "service_name", "region", "period_date"],
    )


def downgrade() -> None:
    op.drop_constraint("uq_cloud_cost", "cloud_costs", type_="unique")
    op.drop_constraint("uq_cloud_metric", "cloud_metrics", type_="unique")
