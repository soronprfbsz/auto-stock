"""rename strategy display_name and short_label

Revision ID: f8a9b0c1d2e3
Revises: b4c5d6e7f8a9
Create Date: 2026-04-03 22:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "f8a9b0c1d2e3"
down_revision: Union[str, None] = "b4c5d6e7f8a9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("UPDATE strategy_config SET display_name='스윙(공시)', short_label='스윙(공시)' WHERE name='swing_strategy'")
    op.execute("UPDATE strategy_config SET display_name='스캘핑', short_label='스캘핑' WHERE name='scalping_strategy'")
    op.execute("UPDATE strategy_config SET display_name='스윙(RSI)', short_label='스윙(RSI)' WHERE name='swing_rsi_momentum_strategy'")
    op.execute("UPDATE strategy_config SET display_name='Dante', short_label='Dante' WHERE name='closing_price_strategy'")
    op.execute("UPDATE strategy_config SET display_name='종가돌파추격', short_label='종가돌파추격' WHERE name='breakout_strategy'")


def downgrade() -> None:
    op.execute("UPDATE strategy_config SET display_name='스윙 전략 (공시 기반)', short_label='공시' WHERE name='swing_strategy'")
    op.execute("UPDATE strategy_config SET display_name='스캘핑 전략 (단기매매)', short_label='스캘핑' WHERE name='scalping_strategy'")
    op.execute("UPDATE strategy_config SET display_name='스윙 전략 (RSI 과매도 + 모멘텀)', short_label='RSI' WHERE name='swing_rsi_momentum_strategy'")
    op.execute("UPDATE strategy_config SET display_name='종가베팅 (단테 Core)', short_label='종가베팅' WHERE name='closing_price_strategy'")
    op.execute("UPDATE strategy_config SET display_name='돌파 추격 (종가 돌파)', short_label='돌파추격' WHERE name='breakout_strategy'")
