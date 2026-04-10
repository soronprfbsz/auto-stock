"""add trade_reason column to trade table

Revision ID: i1a2b3c4d5e6
Revises: h1a2b3c4d5e6
Create Date: 2026-04-10
"""

import sqlalchemy as sa
from alembic import op

revision = "i1a2b3c4d5e6"
down_revision = "h1a2b3c4d5e6"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("trade", sa.Column("trade_reason", sa.String(64), nullable=True))


def downgrade() -> None:
    op.drop_column("trade", "trade_reason")
