"""unique_inprogress_refresh_per_user

Revision ID: f7b1d9e5a8c2
Revises: e6a3b9d4c8f1
Create Date: 2026-04-16 21:00:00.000000

Add a partial unique index on refresh_logs(user_id) WHERE status='in_progress'.

Without this, two concurrent POST /dashboard/refresh requests for the same
user can both pass the has_active_refresh() check before either one writes
its pending log, causing duplicate background collections. The partial
index guarantees at most one in_progress row per user at the DB level, so
the second request hits an IntegrityError that the app can catch and turn
into a 202 "already_running" response.
"""
from typing import Sequence, Union

from alembic import op

revision: str = "f7b1d9e5a8c2"
down_revision: Union[str, None] = "e6a3b9d4c8f1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute(
        """
        CREATE UNIQUE INDEX IF NOT EXISTS uq_refresh_log_user_inprogress
        ON refresh_logs (user_id)
        WHERE status = 'in_progress'
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS uq_refresh_log_user_inprogress")
