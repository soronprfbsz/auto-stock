"""drop short_label

Revision ID: c1d2e3f4a5b6
Revises: f8a9b0c1d2e3
Create Date: 2026-04-03
"""

import sqlalchemy as sa
from alembic import op

revision = "c1d2e3f4a5b6"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade():
    op.drop_column("strategy_config", "short_label")


def downgrade():
    op.add_column(
        "strategy_config",
        sa.Column("short_label", sa.String(16), nullable=True),
    )
