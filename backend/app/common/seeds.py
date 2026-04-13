"""기본 전략 설정 시드 데이터"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.setting.models import StrategyConfig

SEED_CONFIGS = [
    {
        "name": "swing_strategy",
        "display_name": "스윙(공시)",
        "category": "strategy",
        "color": "blue",
        "sort_order": 2,
        "scan_tag": None,
        "is_active": True,
        "config": {
            "strategy_type": "swing",
            "engine_type": "swing",
            "capital_allocation_pct": 0.05,
            "max_hold_days": 10,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "position_ratio": 0.15,
            "partial_take_profit_pct": 0.06,
            "partial_take_profit_ratio": 0.5,
            "no_reaction_days": 3,
            "max_holdings": 7,
            "min_ai_score": 15,
            "gap_limit_pct": 0.08,
            "dart_polling_interval_sec": 120,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.10},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [{"pct": 0.06, "sell_ratio": 0.5}],
                },
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
                "no_reaction": {"is_enabled": True, "days": 3, "min_profit_pct": 0.01},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": False},
            },
            "position_sizing": {
                "min_ratio": 0.25,
                "base_ratio": 0.35,
                "max_ratio": 0.50,
                "tier_max_threshold": 25,
                "tier_base_threshold": 18,
            },
            "risk": {
                "max_position_ratio": 0.15,
                "daily_max_loss_rate": -0.08,
                "max_consecutive_losses": 4,
                "daily_max_trades": 15,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 600,
                "max_concurrent_holdings": 7,
            },
            "guide": {
                "summary": (
                    "DART 공시(잠정실적, 수주, 자사주 매입 등)를 AI가 분석하여 1~2주 보유 스윙 매매를 수행합니다."
                ),
                "buyTiming": (
                    "장 종료 후 16시에 당일 공시를 수집하고 AI가 30점 만점으로 점수화합니다. "
                    "15점 이상 종목을 다음 날 09:45에 매수합니다."
                ),
                "holdTiming": "매일 14시에 보유 종목의 현재가를 확인하여 손절/익절/기간만료 조건을 체크합니다.",
                "sellTiming": "손절 -5% / 익절 +10% / 최대 보유 10거래일 중 하나에 해당하면 매도합니다.",
            },
        },
    },
    {
        "name": "scalping_strategy",
        "display_name": "스캘핑",
        "category": "strategy",
        "color": "red",
        "sort_order": 0,
        "scan_tag": None,
        "is_active": True,
        "config": {
            "strategy_type": "scalping",
            "engine_type": "scalping",
            "capital_allocation_pct": 0.25,
            "min_signal_count": 2,
            "min_buy_signal_count": 2,
            "max_opposing_signals": 1,
            "min_data_length": 5,
            "max_daily_entries_per_stock": 4,
            "loss_reentry_cooldown_minutes": 60,
            "min_trading_value": 300000000,
            "max_spread_pct": 0.015,
            "max_intraday_pullback_pct": 0.07,
            "min_recent_up_candles": 1,
            "min_top_bid_ask_ratio": 1.1,
            "min_top3_bid_ask_ratio": 1.05,
            "momentum_exception_min_change_rate": 3.0,
            "momentum_exception_max_change_rate": 12.0,
            "momentum_exception_min_volume_change_rate": 150.0,
            "momentum_exception_min_trading_value": 100000000,
            "momentum_exception_max_spread_pct": 0.025,
            "momentum_exception_max_intraday_pullback_pct": 0.045,
            "momentum_exception_min_top_bid_ask_ratio": 1.0,
            "momentum_exception_min_top3_bid_ask_ratio": 1.0,
            "skip_ai": False,
            "indicators": {
                "rsi": {"period": 5, "oversold": 30, "overbought": 70},
                "macd": {"fast": 5, "slow": 13, "signal": 6},
                "vwap": {"min_bars": 5, "deviation_threshold": 0.3, "direction_filter": False},
                "volume_ratio": {"ma_period": 20, "threshold": 1.5},
                "bollinger": {"period": 20, "num_std": 2.0},
                "atr": {"period": 14},
            },
            "exit_rules": {
                "stop_loss": {
                    "is_enabled": True,
                    "mode": "atr",
                    "atr_multiplier": 2.0,
                    "min_pct": -0.008,
                    "max_pct": -0.013,
                },
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.02, "atr_multiplier": 2.0},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [{"pct": 0.01, "sell_ratio": 0.4}],
                },
                "trailing_stop": {
                    "is_enabled": True,
                    "atr_multiplier": 1.5,
                    "is_activate_after_partial": True,
                },
                "max_hold": {"is_enabled": True, "mode": "minutes", "value": 12},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": True, "minutes": 3, "threshold_pct": 0.0},
                "force_exit": {"is_enabled": False},
            },
            "screener": {
                "polling_interval_sec": 60,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 1.5,
                "max_change_rate": 8.0,
                "max_price": 500000,
                "min_trading_value": 300000000,
                "max_spread_pct": 0.015,
                "momentum_exception_min_change_rate": 3.0,
                "momentum_exception_max_change_rate": 12.0,
                "momentum_exception_min_volume_change_rate": 150.0,
                "momentum_exception_min_trading_value": 100000000,
                "momentum_exception_max_spread_pct": 0.025,
                "quality_check_limit": 4,
                "quality_cache_ttl_sec": 180,
                "candidate_retention_sec": 300,
                "max_candidates": 20,
            },
            "position_sizing": {
                "min_ratio": 0.25,
                "base_ratio": 0.35,
                "max_ratio": 0.50,
            },
            "risk": {
                "max_position_ratio": 0.2,
                "daily_max_loss_rate": -1.0,
                "max_consecutive_losses": 999,
                "daily_max_trades": 999,
                "daily_max_order_amount": 1000000000,
                "min_order_interval_sec": 120,
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "1분봉 기반 초단기 모멘텀 추종. "
                    "2개 이상 지표가 같은 방향을 보이고 매수 호가 우위가 확인될 때 진입합니다."
                ),
                "buyTiming": (
                    "RSI(5), MACD(5,13,6), VWAP, 볼린저밴드, 거래량 신호가 "
                    "동시에 강해지고 상위 호가 잔량이 매수 우위일 때 매수."
                ),
                "holdTiming": (
                    "호가 스프레드/잔량 필터를 통과한 종목만 진입하고, "
                    "ATR 기반 동적 손절/트레일링 + 분할 익절 규칙을 적용합니다."
                ),
                "sellTiming": "익절 +2% / 분할 +1% / 손절 -0.8~-1.3% / 빠른 실패 3분 / 최대 보유 12분",
            },
        },
    },
    {
        "name": "swing_rsi_momentum_strategy",
        "display_name": "스윙(RSI)",
        "category": "strategy",
        "color": "purple",
        "sort_order": 3,
        "scan_tag": "[RSI모멘텀",
        "is_active": True,
        "config": {
            "strategy_type": "swing_rsi_momentum",
            "engine_type": "swing",
            "capital_allocation_pct": 0.05,
            "max_hold_days": 10,
            "take_profit_pct": 0.03,
            "soft_stop_pct": -0.05,
            "max_holdings": 7,
            "min_rsi_momentum_score": 30,
            "rsi_momentum": {
                "rsi_threshold": 34.0,
                "min_3m_performance": -0.05,
            },
            "scan_universe_limit": 120,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.03},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": False},
                "custom": {"rsi_exit_threshold": 70, "bollinger_upper_exit": True},
            },
            "position_sizing": {
                "min_ratio": 0.25,
                "base_ratio": 0.35,
                "max_ratio": 0.50,
                "tier_max_threshold": 25,
                "tier_base_threshold": 18,
            },
            "risk": {
                "max_position_ratio": 0.15,
                "daily_max_loss_rate": -0.08,
                "max_consecutive_losses": 4,
                "daily_max_trades": 15,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 600,
                "max_concurrent_holdings": 7,
            },
            "guide": {
                "summary": (
                    "jabberw0ckee 전략(Reddit r/swingtrading) 국내 적용. "
                    "최근 3~12개월 고성과 모멘텀 주식이 RSI(14) < 30 과매도에 진입할 때 매수합니다. "
                    "Momentum Effect: 고성과주는 과매도 후 반드시 평균회귀합니다."
                ),
                "buyTiming": (
                    "15:40 장 마감 후 등락률 상하위+거래량 상위 종목의 일봉 RSI를 계산합니다. "
                    "RSI<34 + 3개월 성과 -5% 이상 + 모멘텀 점수≥30인 종목을 후보로 등록. "
                    "다음 날 09:10~09:20에 진입 (VKOSPI 높으면 포지션 50% 축소)."
                ),
                "holdTiming": "매일 14:00에 청산 조건(익절/볼린저상단/RSI70/손절/기간만료)을 체크합니다.",
                "sellTiming": "익절 +3% / 볼린저 상단 도달 / RSI≥70(평균회귀 완료) / Soft Stop -5% / 최대 10거래일",
            },
        },
    },
    {
        "name": "closing_price_strategy",
        "display_name": "Dante(Core)",
        "category": "strategy",
        "color": "orange",
        "sort_order": 4,
        "scan_tag": "[종가베팅",
        "is_active": True,
        "config": {
            "strategy_type": "closing_price",
            "engine_type": "closing_price",
            "capital_allocation_pct": 0.05,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.05,
            "morning_exit_hour": 10,
            "morning_exit_minute": 0,
            "position_ratio": 0.15,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.05},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
            },
            "scanner": {
                "volume_ratio_max": 1.0,
                "high_change_min": 0.07,
                "ma_period": 120,
                "min_trading_value": 500000000,
                "bb_period": 20,
                "bb_num_std": 2.0,
                "max_candidates": 10,
            },
            "position_sizing": {
                "min_ratio": 0.20,
                "base_ratio": 0.30,
                "max_ratio": 0.45,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_position_ratio": 0.15,
                "daily_max_loss_rate": -0.10,
                "max_consecutive_losses": 4,
                "daily_max_trades": 15,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 60,
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "장 마감 직전(15:20) 수급이 소진된 급등주를 매수, "
                    "다음 날 시초가~오전장에서 +3~5% 수익 실현. 보유 최대 1일."
                ),
                "buyTiming": (
                    "15:10 거래량 감소+당일 급등+이평선 위+볼린저 하단 조건으로 스캔. AI 필터 후 15:20~15:30 종가 매수."
                ),
                "holdTiming": "다음 날 09:00부터 손절(-5%)/익절(+3~5%) 체크",
                "sellTiming": "손절 -5% / 익절 +3~5% / 10:00 미상승 시 전량 매도",
            },
        },
    },
    {
        "name": "breakout_strategy",
        "display_name": "Dante(종가돌파추격)",
        "category": "strategy",
        "color": "emerald",
        "sort_order": 5,
        "scan_tag": "[돌파추격",
        "is_active": True,
        "config": {
            "strategy_type": "breakout",
            "engine_type": "breakout",
            "capital_allocation_pct": 0.15,
            "stop_loss_pct": -0.03,
            "take_profit_pct": 0.07,
            "morning_exit_hour": 10,
            "morning_exit_minute": 0,
            "position_ratio": 0.15,
            "max_holdings": 6,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.03},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.07},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
            },
            "scanner": {
                "min_change_rate": 0.03,
                "max_change_rate": 0.25,
                "volume_ratio_min": 1.5,
                "close_vs_high_min": 0.93,
                "close_vs_high_exclude": 0.90,
                "high_lookback": 20,
                "min_trading_value": 500000000,
                "max_candidates": 10,
            },
            "position_sizing": {
                "min_ratio": 0.20,
                "base_ratio": 0.30,
                "max_ratio": 0.45,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_position_ratio": 0.15,
                "daily_max_loss_rate": -0.10,
                "max_consecutive_losses": 4,
                "daily_max_trades": 15,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 60,
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "장중 전고점을 돌파하며 강한 종가를 형성한 종목을 15:20에 매수, "
                    "다음 날 갭업 수익을 실현. 보유 최대 1일."
                ),
                "buyTiming": (
                    "15:10 등락률/거래량 상위에서 전고점 돌파+강한 종가 스캔. AI가 돌파 강도 판단 후 15:20~15:30 매수."
                ),
                "holdTiming": "다음 날 09:00부터 손절(-3%)/익절(+5~10%) 체크",
                "sellTiming": "손절 -3% / 익절 +5~10% / 10:00 미상승 시 전량 매도",
            },
        },
    },
    {
        "name": "pullback_strategy",
        "display_name": "Dante(눌림목반등)",
        "category": "strategy",
        "color": "cyan",
        "sort_order": 6,
        "scan_tag": "[눌림목반등",
        "is_active": True,
        "config": {
            "strategy_type": "pullback",
            "engine_type": "pullback",
            "capital_allocation_pct": 0.30,
            "stop_loss_pct": -0.04,
            "take_profit_pct": 0.05,
            "partial_exit_levels": [0.02, 0.04, 0.05],
            "morning_exit_hour": 10,
            "morning_exit_minute": 30,
            "max_holdings": 6,
            "position_ratio": 0.15,
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.04},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.05},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [
                        {"pct": 0.02, "sell_ratio": 0.33},
                        {"pct": 0.04, "sell_ratio": 0.33},
                        {"pct": 0.05, "sell_ratio": 1.0},
                    ],
                },
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": False},
                "force_exit": {"is_enabled": True, "hour": 10, "minute": 30},
            },
            "scanner": {
                "high_change_min": 0.07,
                "pullback_min": 0.05,
                "pullback_max": 0.10,
                "min_trading_value": 50000000000,
                "ma_short": 5,
                "ma_long": 20,
                "max_bearish_candles": 3,
                "min_score": 50,
                "max_candidates": 10,
            },
            "position_sizing": {
                "min_ratio": 0.20,
                "base_ratio": 0.30,
                "max_ratio": 0.45,
                "tier_max_threshold": 80,
                "tier_base_threshold": 50,
            },
            "risk": {
                "max_position_ratio": 0.15,
                "daily_max_loss_rate": -0.10,
                "max_consecutive_losses": 4,
                "daily_max_trades": 15,
                "daily_max_order_amount": 100000000,
                "min_order_interval_sec": 60,
                "max_concurrent_holdings": 6,
            },
            "guide": {
                "summary": (
                    "당일 +7% 이상 급등 후 고점 대비 -5%~-10% 눌림을 보이되 "
                    "추세를 유지하는 종목에 종가 매수하여 익일 반등을 노리는 전략."
                ),
                "buyTiming": (
                    "15:10 등락률/거래량 상위에서 눌림 패턴 스캔. AI가 눌림의 질 평가(70점 이상) 후 15:20~15:30 매수."
                ),
                "holdTiming": "다음 날 09:00부터 분할 익절(+2%/+4%/+5%) 또는 손절(-4%)",
                "sellTiming": "손절 -4% / 분할 익절 3단계 / 10:30 미상승 시 전량 매도",
            },
        },
    },
    {
        "name": "daytrading_strategy",
        "display_name": "데이트레이딩",
        "category": "strategy",
        "color": "amber",
        "sort_order": 1,
        "scan_tag": "[데이트레이딩",
        "is_active": True,
        "config": {
            "strategy_type": "daytrading",
            "engine_type": "daytrading",
            "capital_allocation_pct": 0.15,
            "position_ratio": 0.12,
            "max_holdings": 3,
            "orb_candle_count": 5,
            "orb_volume_ratio": 1.5,
            "trading_windows": {
                "orb_start": "09:05",
                "orb_end": "10:30",
                "pullback_start": "13:00",
                "pullback_end": "14:20",
                "force_exit_start": "15:15",
                "force_exit_end": "15:20",
            },
            "screening": {
                "min_trading_value": 30_000_000_000,
                "min_volume_change_ratio": 2.0,
                "min_change_rate": 0.02,
                "max_change_rate": 0.10,
                "max_spread_pct": 0.01,
                "scan_pool_size": 100,
            },
            "entry_filters": {
                "max_intraday_pullback_pct": 0.04,
                "min_recent_up_candles": 2,
                "require_above_vwap": True,
                "max_rsi": 75,
            },
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022, "atr_multiplier": 1.5},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
                "partial_take_profit": {
                    "is_enabled": True,
                    "levels": [{"pct": 0.025, "sell_ratio": 0.5}],
                },
                "trailing_stop": {"is_enabled": False},
                "max_hold": {"is_enabled": False},
                "no_reaction": {"is_enabled": False},
                "fast_fail": {"is_enabled": True, "minutes": 3, "threshold_pct": 0.0},
                "force_exit": {"is_enabled": False},
                "custom": {"vwap_exit": True, "post_partial_vwap_exit": True},
            },
            "position_sizing": {
                "min_ratio": 0.30,
                "base_ratio": 0.40,
                "max_ratio": 0.50,
            },
            "risk": {
                "max_position_ratio": 0.12,
                "daily_max_loss_rate": -1.0,
                "max_consecutive_losses": 999,
                "consecutive_loss_cooldown_min": 30,
                "daily_max_trades": 999,
                "max_concurrent_holdings": 3,
                "same_stock_loss_cooldown_min": 20,
                "max_loss_per_stock_per_day": 2,
                "daily_max_order_amount": 1_000_000_000,
                "min_order_interval_sec": 60,
            },
            "ai": {
                "role": "block_only",
                "top_n_candidates": 5,
            },
            "guide": {
                "summary": (
                    "장 초반 강한 수급 종목을 오프닝 레인지 돌파(ORB)로 포착하여 "
                    "당일 안에 전량 청산하는 모멘텀 데이트레이딩."
                ),
                "buyTiming": (
                    "09:00~09:05 오프닝 레인지 계산 후 09:05~10:30에 "
                    "OR 고가 돌파 + VWAP 위 + 거래량 1.5배 확인 시 매수."
                ),
                "holdTiming": ("손절 -2.2% / 빠른 실패 3분 / VWAP+저점 이탈 / 분할 익절 +2.5%(50%) + +4.5%(전량)."),
                "sellTiming": ("15:15 미청산 포지션 강제 청산 시작, 15:20까지 전량 종료. overnight 보유 금지."),
            },
        },
    },
]


async def seed_strategy_configs(db: AsyncSession) -> None:
    """시드 데이터 중 DB에 없는 항목만 추가"""
    existing_configs = await db.execute(select(StrategyConfig.name))
    existing_names = {r.name for r in existing_configs.all()}
    added = 0
    for seed in SEED_CONFIGS:
        if seed["name"] not in existing_names:
            db.add(StrategyConfig(**seed))
            added += 1
    if added:
        await db.commit()


async def reset_to_defaults(db: AsyncSession) -> None:
    """전략 설정을 시스템 기본값으로 초기화"""
    existing_configs = await db.execute(select(StrategyConfig))
    existing_by_name = {cfg.name: cfg for cfg in existing_configs.scalars().all()}

    for seed in SEED_CONFIGS:
        existing = existing_by_name.get(seed["name"])
        if existing:
            existing.display_name = seed["display_name"]
            existing.category = seed["category"]
            existing.config = seed["config"]
            existing.is_active = seed["is_active"]
            existing.color = seed.get("color")
            existing.sort_order = seed.get("sort_order", 99)
            existing.scan_tag = seed.get("scan_tag")
        else:
            db.add(StrategyConfig(**seed))
    await db.commit()
