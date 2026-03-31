"""add strategy_type to holding and trade

Revision ID: c3d4e5f6a7b8
Revises: b2c3d4e5f6a7
Create Date: 2026-03-31 10:00:00.000000
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "c3d4e5f6a7b8"
down_revision: Union[str, None] = "b2c3d4e5f6a7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # holding 테이블
    op.drop_constraint("holding_stock_code_key", "holding", type_="unique")
    op.add_column(
        "holding",
        sa.Column("strategy_type", sa.String(16), nullable=False, server_default="swing"),
    )
    op.create_unique_constraint(
        "uq_holding_stock_code_strategy", "holding", ["stock_code", "strategy_type"],
    )
    op.execute("COMMENT ON COLUMN holding.strategy_type IS '매수 전략 (swing, scalping)'")

    # trade 테이블
    op.add_column(
        "trade",
        sa.Column("strategy_type", sa.String(16), nullable=True),
    )
    op.execute("COMMENT ON COLUMN trade.strategy_type IS '매매 전략 (swing, scalping)'")


def downgrade() -> None:
    op.drop_column("trade", "strategy_type")
    op.drop_constraint("uq_holding_stock_code_strategy", "holding", type_="unique")
    op.drop_column("holding", "strategy_type")
    op.create_unique_constraint("holding_stock_code_key", "holding", ["stock_code"])
