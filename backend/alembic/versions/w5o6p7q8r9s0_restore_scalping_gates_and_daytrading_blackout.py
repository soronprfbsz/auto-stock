"""scalping_vwap 누락 3 키 복원 + daytrading 14시 진입 blackout 도입

Revision ID: w5o6p7q8r9s0
Revises: v4n5o6p7q8r9
Create Date: 2026-05-28 12:30:00.000000

scalping_vwap_strategy.tick_screening 에 t2→u3 마이그레이션에서 누락된 3 키 복원:
  - max_daily_losses_per_stock=2 (같은 종목 N회 손절 후 당일 추가 진입 차단)
  - post_sell_cooldown_sec=300  (같은 종목 매도 직후 재매수 차단)
  - trend_gate_warmup_min=30    (09:00~+30분 추세 4게이트 skip = baseline 미정착 헛발동 회피)

근거: docs/strategy-tuning.md §149·§104. day-1(2026-05-28) 034220 09:29 손절→09:31 재매수(-1,360),
242040 10:57 익절→10:58 재매수(-3,550) 가 정확히 이 게이트가 필요한 패턴.

daytrading_strategy.trading_windows 에 entry_blackout_windows 추가:
  - [{"start":"14:00","end":"15:00"}] — 14시 한 시간 진입 차단

근거: docs/strategy-tuning.md §210. 14시 진입 14건 14% -14,933 손실 심화, 12·13·15시는 +.
엔진은 blackout 동안 _run_scan(KIS REST 폴링) skip + 신규 진입 평가 단락 → 불필요 API 콜 차단.

idempotent: jsonb_set 사용, 키가 이미 있으면 덮어쓰기.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "w5o6p7q8r9s0"
down_revision: Union[str, None] = "v4n5o6p7q8r9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # ── scalping_vwap_strategy: tick_screening 에 3 키 복원 ──
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            jsonb_set(
                jsonb_set(
                    config,
                    '{tick_screening,max_daily_losses_per_stock}',
                    '2'::jsonb,
                    true
                ),
                '{tick_screening,post_sell_cooldown_sec}',
                '300'::jsonb,
                true
            ),
            '{tick_screening,trend_gate_warmup_min}',
            '30'::jsonb,
            true
        )
        WHERE name = 'scalping_vwap_strategy'
    """)

    # ── daytrading_strategy: trading_windows.entry_blackout_windows 추가 ──
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            config,
            '{trading_windows,entry_blackout_windows}',
            '[{"start": "14:00", "end": "15:00"}]'::jsonb,
            true
        )
        WHERE name = 'daytrading_strategy'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE strategy_config
        SET config = (config #- '{tick_screening,max_daily_losses_per_stock}'
                            #- '{tick_screening,post_sell_cooldown_sec}'
                            #- '{tick_screening,trend_gate_warmup_min}')
        WHERE name = 'scalping_vwap_strategy'
    """)
    op.execute("""
        UPDATE strategy_config
        SET config = config #- '{trading_windows,entry_blackout_windows}'
        WHERE name = 'daytrading_strategy'
    """)
