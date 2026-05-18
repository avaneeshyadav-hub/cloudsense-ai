"""merge_azure_and_token_usage_heads

Revision ID: 1852aab6ec8e
Revises: b2d9f3c8a157, c9d8e7f6a5b4
Create Date: 2026-04-24 15:24:13.307534

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '1852aab6ec8e'
down_revision: Union[str, Sequence[str], None] = ('b2d9f3c8a157', 'c9d8e7f6a5b4')
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    pass


def downgrade() -> None:
    """Downgrade schema."""
    pass
