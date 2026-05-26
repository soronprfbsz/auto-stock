"""seed swing_ma20_pullback_strategy 행

Revision ID: p8h9i0j1k2l3
Revises: o7g8h9i0j1k2
Create Date: 2026-05-26 18:30:00.000000

주린맵 MA20 눌림목 + 거래량 동반 반등 전략(2026-05-26 백테스트 도입 결정)을
운영 DB의 strategy_config에 등록한다.

seeds.py도 동일 시드를 가지지만, API 서버가 운영 중인 상태에서 안전하게
신규 행을 보장하기 위해 idempotent INSERT(ON CONFLICT DO NOTHING)로 적용.

is_active=True로 즉시 가동 — 마이그레이션 적용 후 trading-engine 재시작 시
바로 다음 영업일 15:40 분석부터 활성화된다.
"""

import json
from typing import Sequence, Union

from alembic import op

revision: str = "p8h9i0j1k2l3"
down_revision: Union[str, None] = "o7g8h9i0j1k2"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_CONFIG = {
    "strategy_type": "swing_ma20_pullback",
    "engine_type": "swing",
    "capital_allocation_pct": 0.10,
    "max_hold_days": 10,
    "take_profit_pct": 0.10,
    "stop_loss_pct": -0.05,
    "max_holdings": 7,
    "min_ma20_pullback_score": 30,
    "ma20_pullback": {
        "ma20_tolerance": 0.02,
        "vol_ratio_min": 1.3,
        "near_52w_low_factor": 1.03,
    },
    "scan_universe_limit": 100,
    "exit_rules": {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.10},
        "partial_take_profit": {"is_enabled": False, "levels": []},
        "trailing_stop": {"is_enabled": False},
        "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
        "no_reaction": {"is_enabled": False},
        "fast_fail": {"is_enabled": False},
        "force_exit": {"is_enabled": False},
    },
    "position_sizing": {
        "min_ratio": 0.25,
        "base_ratio": 0.35,
        "max_ratio": 0.50,
        "tier_max_threshold": 70,
        "tier_base_threshold": 45,
    },
    "risk": {"max_concurrent_holdings": 7},
    "guide": {
        "summary": (
            "주린맵 MA20 눌림목 + 거래량 동반 반등 전략. "
            "백테스트(2024-05~2026-05, KOSPI 대형주 100종목·769거래) "
            "누적 +1.50M, 최근 6개월 +4.44M 흑자(평균회귀 전략 전반 부진 환경에서도 작동)."
        ),
        "buyTiming": (
            "15:40~15:50 KOSPI 대형주 100 일봉 스캔. "
            "|close-MA20|/MA20 ≤ 2% AND close > 전일종가 AND 거래량 ≥ 20일평균×1.3 "
            "AND 260일 저점+3% 외. 익일 09:45 진입."
        ),
        "holdTiming": "매일 14:00 기본 청산(익절/손절/기간만료) 점검. 평균 보유 ≈ 7거래일.",
        "sellTiming": "익절 +10% / 손절 -5% / 최대 10거래일 (손익비 1:2)",
    },
}


def upgrade() -> None:
    config_json = json.dumps(_CONFIG, ensure_ascii=False).replace("'", "''")
    # id 컬럼은 모델에 Python-side default(uuid4)만 있어 raw SQL INSERT에서는 NULL이 된다.
    # Postgres 내장 gen_random_uuid()로 채운다. 후속 마이그레이션 q9i0j1k2l3m4가
    # ALTER COLUMN id SET DEFAULT gen_random_uuid()로 영구화하므로 이후 마이그레이션부터는
    # id 명시 없이도 동작하지만, 이 마이그레이션은 그 ALTER 이전 단계라 명시한다.
    op.execute(f"""
        INSERT INTO strategy_config (
            id, name, display_name, category, color, sort_order, scan_tag, is_active, config
        )
        VALUES (
            gen_random_uuid(),
            'swing_ma20_pullback_strategy',
            '스윙(MA20)',
            'strategy',
            'teal',
            8,
            '[MA20눌림목',
            true,
            '{config_json}'::jsonb
        )
        ON CONFLICT (name) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DELETE FROM strategy_config WHERE name = 'swing_ma20_pullback_strategy'")
