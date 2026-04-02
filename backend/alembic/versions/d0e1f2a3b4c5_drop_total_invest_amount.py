"""drop total_invest_amount from holding table

Revision ID: d0e1f2a3b4c5
Revises: c9d0e1f2a3b4
Create Date: 2026-04-02 16:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "d0e1f2a3b4c5"
down_revision: Union[str, None] = "c9d0e1f2a3b4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.drop_column("holding", "total_invest_amount")


def downgrade() -> None:
    op.add_column(
        "holding",
        sa.Column("total_invest_amount", sa.BigInteger(), nullable=True),
    )
    # 기존 데이터 복원: quantity * average_buy_price
    op.execute("UPDATE holding SET total_invest_amount = quantity * average_buy_price")
    op.alter_column("holding", "total_invest_amount", nullable=False)
