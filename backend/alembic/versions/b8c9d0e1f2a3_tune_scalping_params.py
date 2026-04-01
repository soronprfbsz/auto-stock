"""tune scalping indicator params and exit rules

Revision ID: b8c9d0e1f2a3
Revises: a7b8c9d0e1f2
Create Date: 2026-04-01 22:00:00.000000
"""
from typing import Sequence, Union

from alembic import op

revision: str = "b8c9d0e1f2a3"
down_revision: Union[str, None] = "a7b8c9d0e1f2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 인디케이터 파라미터 튜닝
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(config, '{indicators}', '{
            "rsi": {"period": 5, "oversold": 30, "overbought": 70},
            "macd": {"fast": 5, "slow": 13, "signal": 6},
            "vwap": {"min_bars": 5, "deviation_threshold": 0.3, "direction_filter": false},
            "volume_ratio": {"ma_period": 20, "threshold": 1.5},
            "bollinger": {"period": 20, "num_std": 2.0},
            "atr": {"period": 14}
        }'::jsonb)
        WHERE name = 'scalping_strategy'
    """)
    # 보유시간 20분, min_data_length 15
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            jsonb_set(config, '{exit_rules,max_hold_minutes}', '20'),
            '{min_data_length}', '15'
        )
        WHERE name = 'scalping_strategy'
    """)
    # 스크리너 min_change_rate 0.5
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(config, '{screener,min_change_rate}', '0.5')
        WHERE name = 'scalping_strategy'
    """)
    # skip_ai 옵션 추가
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(config, '{skip_ai}', 'false')
        WHERE name = 'scalping_strategy'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(config, '{indicators}', '{
            "rsi": {"period": 9, "oversold": 30, "overbought": 70},
            "macd": {"fast": 8, "slow": 17, "signal": 9},
            "vwap": {"min_bars": 5, "deviation_threshold": 0.8, "direction_filter": false},
            "volume_ratio": {"ma_period": 20, "threshold": 2.0},
            "atr": {"period": 14}
        }'::jsonb)
        WHERE name = 'scalping_strategy'
    """)
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            jsonb_set(config, '{exit_rules,max_hold_minutes}', '60'),
            '{min_data_length}', '30'
        )
        WHERE name = 'scalping_strategy'
    """)
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(config, '{screener,min_change_rate}', '2.0')
        WHERE name = 'scalping_strategy'
    """)
