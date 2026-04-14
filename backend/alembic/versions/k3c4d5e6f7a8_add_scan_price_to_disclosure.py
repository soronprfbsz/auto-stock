"""add scan_price to disclosure

Revision ID: k3c4d5e6f7a8
Revises: j2b3c4d5e6f7
Create Date: 2026-04-14 10:30:00.000000
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "k3c4d5e6f7a8"
down_revision: Union[str, None] = "j2b3c4d5e6f7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("disclosure", sa.Column("scan_price", sa.Integer(), nullable=True))


def downgrade() -> None:
    op.drop_column("disclosure", "scan_price")
