"""widen scan_detail block_reason

Revision ID: 0f1e2d3c4b5a
Revises: f8a9b0c1d2e3
Create Date: 2026-04-07 14:45:00
"""

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = "0f1e2d3c4b5a"
down_revision = "f8a9b0c1d2e3"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.alter_column(
        "scan_detail",
        "block_reason",
        existing_type=sa.String(length=100),
        type_=sa.String(length=2000),
        existing_nullable=True,
    )


def downgrade() -> None:
    op.alter_column(
        "scan_detail",
        "block_reason",
        existing_type=sa.String(length=2000),
        type_=sa.String(length=100),
        existing_nullable=True,
    )
