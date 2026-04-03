"""add strategy metadata columns to strategy_config

Revision ID: f2a3b4c5d6e7
Revises: e1f2a3b4c5d6
Create Date: 2026-04-03 16:00:00.000000
"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "f2a3b4c5d6e7"
down_revision: Union[str, None] = "e1f2a3b4c5d6"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("strategy_config", sa.Column("short_label", sa.String(16), nullable=True))
    op.add_column("strategy_config", sa.Column("color", sa.String(16), nullable=True))
    op.add_column("strategy_config", sa.Column("sort_order", sa.Integer(), server_default="99", nullable=False))
    op.add_column("strategy_config", sa.Column("scan_tag", sa.String(32), nullable=True))

    # 기존 데이터 업데이트
    op.execute("UPDATE strategy_config SET short_label='스윙(공시)', color='blue', sort_order=0 WHERE name='swing_strategy'")
    op.execute("UPDATE strategy_config SET short_label='스윙(RSI)', color='purple', sort_order=1, scan_tag='[RSI모멘텀' WHERE name='swing_rsi_momentum_strategy'")
    op.execute("UPDATE strategy_config SET short_label='Dante', color='orange', sort_order=2, scan_tag='[종가베팅' WHERE name='closing_price_strategy'")
    op.execute("UPDATE strategy_config SET short_label='종가돌파추격', color='emerald', sort_order=3, scan_tag='[돌파추격' WHERE name='breakout_strategy'")
    op.execute("UPDATE strategy_config SET short_label='스캘핑', color='red', sort_order=4 WHERE name='scalping_strategy'")


def downgrade() -> None:
    op.drop_column("strategy_config", "scan_tag")
    op.drop_column("strategy_config", "sort_order")
    op.drop_column("strategy_config", "color")
    op.drop_column("strategy_config", "short_label")
