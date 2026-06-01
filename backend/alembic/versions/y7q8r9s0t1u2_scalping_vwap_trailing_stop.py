"""scalping_vwap 트레일링 익절 보호 활성화 + 재진입 하루 1회 제한

Revision ID: y7q8r9s0t1u2
Revises: x6p7q8r9s0t1
Create Date: 2026-06-01 09:40:00.000000

scalping_vwap_strategy.tick_exit 트레일링 활성화:
  - trailing_stop_activation_pct: 0.0 → 0.015 (고점 +1.5% 도달 시 무장)
  - trailing_stop_drop_pct:       0.0 → 0.01  (고점 대비 1.0% 되밀리면 현재가 청산)

근거: 2026-06-01 실거래. scalping_vwap 은 고정 TP 없이(tp=9.99) -2% SL 또는 5분
timeout 만으로 청산 → 034220(LG디스플레이) 가 +2% 고점을 찍어도 보호 장치가 없어
-2% SL 까지 반락하면 이익을 전부 토해내는 휩쏘 위험. 트레일링으로 의미 있는 수익
(+1.5%)에 도달한 포지션만 고점 대비 1.0% 반락 시 확정한다. winners 는 계속 태우되
(+3.4% 케이스는 +2.4% 부근까지 보호) 반락만 차단. +1.5% 미만 포지션은 보호 대상이
아니라 기존대로 SL/timeout 으로 간다.

scalping_vwap_strategy.max_daily_entries_per_stock: 3 → 1 (같은 종목 하루 1회 진입):
  근거: 같은 날 같은 종목 재진입 4건 승률 0%·평균 -1.0% (첫 진입 47%·+0.27%). 034220
  09:06 진입 +3.4% 익절 → post_sell_cooldown(300s) 만료 13초 후 09:16 재진입 -2.0% 손절.
  1차가 이익이면 손실 기반 가드(losses/streak)가 리셋되고 cap 3 이라 재진입이 통과했음.
  cap=1 로 VWAP 바운스 1회만 취하고 소진된 종목 재진입을 원천 차단.

idempotent: jsonb_set 사용, 키가 이미 있으면 덮어쓰기.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "y7q8r9s0t1u2"
down_revision: Union[str, None] = "x6p7q8r9s0t1"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            jsonb_set(
                config,
                '{tick_exit,trailing_stop_activation_pct}',
                '0.015'::jsonb,
                true
            ),
            '{tick_exit,trailing_stop_drop_pct}',
            '0.01'::jsonb,
            true
        )
        WHERE name = 'scalping_vwap_strategy'
    """)
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            config,
            '{max_daily_entries_per_stock}',
            '1'::jsonb,
            true
        )
        WHERE name = 'scalping_vwap_strategy'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            config,
            '{max_daily_entries_per_stock}',
            '3'::jsonb,
            true
        )
        WHERE name = 'scalping_vwap_strategy'
    """)
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            jsonb_set(
                config,
                '{tick_exit,trailing_stop_activation_pct}',
                '0.0'::jsonb,
                true
            ),
            '{tick_exit,trailing_stop_drop_pct}',
            '0.0'::jsonb,
            true
        )
        WHERE name = 'scalping_vwap_strategy'
    """)
