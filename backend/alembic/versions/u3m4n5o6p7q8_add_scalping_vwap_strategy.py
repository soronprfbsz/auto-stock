"""scalping_vwap 전략 등록 (오전 VWAP 회귀 5분 바운스)

Revision ID: u3m4n5o6p7q8
Revises: t2l3m4n5o6p7
Create Date: 2026-05-27 16:30:00.000000

신규 스캘핑 전략 "스캘핑(VWAP)"(2026-05-27 백테스트 C1 도입)을 운영 DB에 등록한다.
구 scalping·scalping_morning(앞 마이그레이션 t2 에서 제거)을 대체하는 유일 틱 스캘핑 전략.

- 공유 틱 레이어(TickEngine) + entry_mode="range_and_vwap".
- 진입: 오전(≤10시) & 전일比 ≤12% & 레인지 하단(≤0.25) AND 당일 VWAP 근처(≤+0.2%).
- 청산: 고정 300초(5분) + 재난 SL −2% (조기 TP/be_plus/trailing 없음).
- ⚠️ 표본 3거래일·체제의존 → forward 데이터 수집이 1차 목적. 소액(0.05)·daily_max_loss −10%.

seeds.py 도 동일 시드를 갖지만 seed_strategy_configs 는 "없는 행만 add" 이므로,
운영 DB 신규 등록은 이 마이그레이션이 담당한다(idempotent INSERT).
"""

import json
from typing import Sequence, Union

from alembic import op

revision: str = "u3m4n5o6p7q8"
down_revision: Union[str, None] = "t2l3m4n5o6p7"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_CONFIG = {
    "strategy_type": "scalping_vwap",
    "engine_type": "scalping",
    "capital_allocation_pct": 0.05,
    "min_signal_count": 2,
    "min_buy_signal_count": 2,
    "max_opposing_signals": 1,
    "min_data_length": 5,
    "max_daily_entries_per_stock": 3,
    "stop_loss_reentry_cooldown_minutes": 15,
    "fast_fail_reentry_cooldown_minutes": 3,
    "max_open_drop_pct": -0.01,
    "min_trading_value": 300000000,
    "max_spread_pct": 0.015,
    "min_top_bid_ask_ratio": 1.1,
    "min_top3_bid_ask_ratio": 1.05,
    "regime_filter_enabled": True,
    "market_crash_threshold": -0.015,
    "adx_trending_threshold": 25.0,
    "adx_min_candles": 30,
    "max_gap_down_pct": -0.02,
    "skip_ai": False,
    "indicators": {
        "rsi": {"period": 9, "oversold": 35, "overbought": 70},
        "macd": {"fast": 5, "slow": 13, "signal": 6},
        "vwap": {"min_bars": 5, "deviation_threshold": 1.0, "direction_filter": False},
        "volume_ratio": {"ma_period": 20, "threshold": 2.0},
        "bollinger": {"period": 20, "num_std": 2.0},
        "atr": {"period": 14},
    },
    "exit_rules": {
        "take_profit": {"is_enabled": False, "mode": "fixed", "pct": 0.02},
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.02},
        "max_hold": {"is_enabled": True, "mode": "minutes", "value": 5},
    },
    "screener": {
        "polling_interval_sec": 60,
        "min_volume_change_rate": 100.0,
        "min_change_rate": 2.0,
        "max_change_rate": 12.0,
        "max_price": 500000,
        "min_price": 3000,
        "min_trading_value": 1000000000,
        "momentum_exception_min_trading_value": 300000000,
        "max_spread_pct": 0.015,
        "quality_check_limit": 4,
        "quality_cache_ttl_sec": 180,
        "candidate_retention_sec": 300,
        "max_candidates": 20,
    },
    "tick_screening": {
        "min_change_pct": 0.8,
        "min_exec_strength": 100.0,
        "max_change_pct": 12.0,
        "min_volume_ratio": 0.003,
        "vwap_drop_block_pct": 0.008,
        "day_drop_from_high_pct": -0.02,
        "day_drop_from_open_pct": -0.005,
        "max_drop_from_high_single_pct": -0.07,
        "min_day_high_change_pct": 0.03,
        "inactive_prev_day_ratio": 0.10,
        "max_pullback_attempts_per_wave": 5,
        "min_5m_up_candles": 2,
        "require_5m_rising_close": True,
        "min_tick_rate_per_min": 120,
        "min_price": 3000,
        "lunch_pause_start_hhmm": 0,
        "lunch_pause_end_hhmm": 0,
        "loss_streak_cooldown_min": 15,
        "loss_streak_hard_limit": 4,
        "blacklist_ttl_min": {"low_tick_rate": 0},
        "max_entry_hhmm": 1100,
        "range_bottom_threshold": 0.25,
        "entry_mode": "range_and_vwap",
        "vwap_max_gap_pct": 0.002,
    },
    "tick_exit": {
        "orderbook_imbalance": {"tp": 9.99, "sl": -0.02, "timeout": 300},
        "strength_surge": {"tp": 9.99, "sl": -0.02, "timeout": 300},
        "range_bottom_entry": {"tp": 9.99, "sl": -0.02, "timeout": 300},
        "vwap_reversion_entry": {"tp": 9.99, "sl": -0.02, "timeout": 300},
        "tick_impulse": {"tp": 9.99, "sl": -0.02, "timeout": 300},
        "volume_spike": {"tp": 9.99, "sl": -0.02, "timeout": 300},
        "no_momentum_sec": 999999,
        "no_momentum_min_loss_pct": -0.02,
        "be_plus_sec": 999999,
        "be_plus_pct": 9.99,
        "trailing_stop_activation_pct": 0.0,
        "trailing_stop_drop_pct": 0.0,
        "min_sl_ticks": 3,
    },
    "risk": {
        "max_concurrent_holdings": 3,
        "daily_max_loss_rate": -0.10,
    },
    "guide": {
        "summary": (
            "오전(09:00~11:00) 한정 VWAP 회귀 5분 바운스 스캘핑. 과열되지 않은(전일比 ≤12%) "
            "종목이 레인지 하단이면서 당일 VWAP 근처/이하일 때 진입, 5분 보유 후 청산."
        ),
        "buyTiming": (
            "KST 11:00 이전 + 전일比 ≤12% + 60초 레인지 하단 25% 이내 AND 현재가 ≤ 당일 VWAP×1.002. "
            "배분액 = 전략자본 × 1/최대보유수 (slot-balanced)"
        ),
        "holdTiming": "고정 300초(5분) 보유 + 재난 손절 −2%. 조기 익절 없음(5분 바운스 수취).",
    },
}


def upgrade() -> None:
    config_json = json.dumps(_CONFIG, ensure_ascii=False).replace("'", "''")
    op.execute(f"""
        INSERT INTO strategy_config (
            id, name, display_name, category, color, sort_order, scan_tag, is_active, config
        )
        VALUES (
            gen_random_uuid(),
            'scalping_vwap_strategy',
            '스캘핑(VWAP)',
            'strategy',
            'pink',
            8,
            NULL,
            true,
            '{config_json}'::jsonb
        )
        ON CONFLICT (name) DO NOTHING
    """)


def downgrade() -> None:
    op.execute("DELETE FROM strategy_config WHERE name = 'scalping_vwap_strategy'")
