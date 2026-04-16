"""add filter_passed to scan_log

Revision ID: l4d5e6f7a8b9
Revises: k3c4d5e6f7a8
Create Date: 2026-04-16 00:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "l4d5e6f7a8b9"
down_revision: Union[str, None] = "k3c4d5e6f7a8"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("scan_log", sa.Column("filter_passed", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    op.drop_column("scan_log", "filter_passed")
