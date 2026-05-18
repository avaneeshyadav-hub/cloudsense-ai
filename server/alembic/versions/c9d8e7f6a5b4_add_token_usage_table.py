"""add_token_usage_table

Revision ID: c9d8e7f6a5b4
Revises: f7b1d9e5a8c2
Create Date: 2026-04-23 00:00:00.000000

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "c9d8e7f6a5b4"
down_revision: Union[str, Sequence[str], None] = "f7b1d9e5a8c2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "token_usage",
        sa.Column("id", sa.Integer(), autoincrement=True, nullable=False),
        sa.Column("query_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "timestamp",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("role", sa.String(20), nullable=False),
        sa.Column("input_tokens", sa.Integer(), nullable=False),
        sa.Column("output_tokens", sa.Integer(), nullable=False),
        sa.Column("total_tokens", sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="SET NULL"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_token_usage_query_id", "token_usage", ["query_id"])
    op.create_index("ix_token_usage_user_id", "token_usage", ["user_id"])


def downgrade() -> None:
    op.drop_index("ix_token_usage_user_id", table_name="token_usage")
    op.drop_index("ix_token_usage_query_id", table_name="token_usage")
    op.drop_table("token_usage")
