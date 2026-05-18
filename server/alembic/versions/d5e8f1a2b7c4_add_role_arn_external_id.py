"""add_role_arn_external_id_to_cloud_configurations

Revision ID: d5e8f1a2b7c4
Revises: c4f2a8e91b03
Create Date: 2026-04-15 18:00:00.000000

Add role_arn and external_id columns to cloud_configurations for
STS AssumeRole-based credential flow.
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "d5e8f1a2b7c4"
down_revision: Union[str, Sequence[str], None] = "c4f2a8e91b03"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("cloud_configurations", sa.Column("role_arn", sa.String(255), nullable=True))
    op.add_column("cloud_configurations", sa.Column("external_id", sa.String(100), nullable=True))


def downgrade() -> None:
    op.drop_column("cloud_configurations", "external_id")
    op.drop_column("cloud_configurations", "role_arn")
