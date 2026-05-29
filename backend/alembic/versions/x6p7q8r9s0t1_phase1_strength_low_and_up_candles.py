"""Phase1 게이트 완화: scalping_vwap strength_low + daytrading not_enough_up_candles

Revision ID: x6p7q8r9s0t1
Revises: w5o6p7q8r9s0
Create Date: 2026-05-29 13:00:00.000000

strategy-tuning.md 2026-05-29 분석 [GE] 신뢰선 도달 항목 2건 완화:

1) scalping_vwap_strategy.tick_screening.min_exec_strength 100 → 80
   [GE] strength_low n=123(신뢰선): 막힌 틱 평균 +0.375%·57% 상승 — 명확한 과차단.
   tick_evaluator.py: avg_exec_strength < min_exec_strength 면 차단,
   < min×0.7(=56) 이면 strength_very_low 3분 블랙리스트(배율 0.7 유지).

2) daytrading_strategy.entry_filters.min_recent_up_candles 2 → 1
   daytrading_strategy.vwap_pullback.min_recent_up_candles 2 → 1
   [GE] not_enough_up_candles n=102(신뢰선): 막힌 틱 +0.237%·51% 상승 — 명확한 과차단.
   ORB(orb_detector) + VWAP풀백(vwap_pullback) 두 진입 경로의 동일 라벨.
   최근 3봉 중 양봉 1개면 통과 = 3봉 전부 음봉인 명백한 하락만 차단.
   (vwap_fallback_filters 의 강화 필터=3 은 위험 경로라 변경하지 않음 — seeds 기본값 유지.)

idempotent: jsonb_set 사용.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "x6p7q8r9s0t1"
down_revision: Union[str, None] = "w5o6p7q8r9s0"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # 1) scalping_vwap: strength_low 완화
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            config,
            '{tick_screening,min_exec_strength}',
            '80.0'::jsonb,
            true
        )
        WHERE name = 'scalping_vwap_strategy'
    """)

    # 2) daytrading: not_enough_up_candles 완화 (ORB + VWAP풀백 두 경로)
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            jsonb_set(
                config,
                '{entry_filters,min_recent_up_candles}',
                '1'::jsonb,
                true
            ),
            '{vwap_pullback,min_recent_up_candles}',
            '1'::jsonb,
            true
        )
        WHERE name = 'daytrading_strategy'
    """)


def downgrade() -> None:
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            config,
            '{tick_screening,min_exec_strength}',
            '100.0'::jsonb,
            true
        )
        WHERE name = 'scalping_vwap_strategy'
    """)
    op.execute("""
        UPDATE strategy_config
        SET config = jsonb_set(
            jsonb_set(
                config,
                '{entry_filters,min_recent_up_candles}',
                '2'::jsonb,
                true
            ),
            '{vwap_pullback,min_recent_up_candles}',
            '2'::jsonb,
            true
        )
        WHERE name = 'daytrading_strategy'
    """)
