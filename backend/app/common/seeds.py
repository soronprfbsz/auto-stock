"""기본 전략 설정 시드 데이터"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.model import StrategyConfig

SEED_CONFIGS = [
    {
        "name": "swing_strategy",
        "display_name": "스윙 전략 (공시 기반)",
        "category": "strategy",
        "is_active": True,
        "config": {
            "strategy_type": "swing",
            "engine_type": "swing",
            "capital_allocation_pct": 0.4,
            "max_hold_days": 10,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "position_ratio": 0.10,
            "partial_take_profit_pct": 0.06,
            "partial_take_profit_ratio": 0.5,
            "no_reaction_days": 3,
            "max_holdings": 5,
            "min_ai_score": 18,
            "gap_limit_pct": 0.08,
            "dart_polling_interval_sec": 120,
            "risk": {
                "max_position_ratio": 0.1,
                "daily_max_loss_rate": -0.03,
                "max_consecutive_losses": 3,
                "daily_max_trades": 10,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 600,
                "max_concurrent_holdings": 5,
            },
            "guide": {
                "summary": "DART 공시(잠정실적, 수주, 자사주 매입 등)를 AI가 분석하여 1~2주 보유 스윙 매매를 수행합니다.",
                "buyTiming": "장 종료 후 16시에 당일 공시를 수집하고 AI가 30점 만점으로 점수화합니다. 18점 이상 종목을 다음 날 09:45에 매수합니다.",
                "holdTiming": "매일 14시에 보유 종목의 현재가를 확인하여 손절/익절/기간만료 조건을 체크합니다.",
                "sellTiming": "손절 -5% / 익절 +10% / 최대 보유 10거래일 중 하나에 해당하면 매도합니다.",
            },
        },
    },
    {
        "name": "scalping_strategy",
        "display_name": "스캘핑 전략 (단기매매)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "scalping",
            "engine_type": "scalping",
            "capital_allocation_pct": 0.3,
            "min_signal_count": 2,
            "min_data_length": 30,
            "indicators": {
                "rsi": {"period": 9, "oversold": 30, "overbought": 70},
                "macd": {"fast": 8, "slow": 17, "signal": 9},
                "vwap": {"min_bars": 5, "deviation_threshold": 0.8, "direction_filter": False},
                "volume_ratio": {"ma_period": 20, "threshold": 2.0},
                "atr": {"period": 14},
            },
            "exit_rules": {
                "stop_loss_atr_multiplier": 1.0,
                "take_profit_pct": 0.01,
                "partial_take_profit_pct": 0.006,
                "partial_take_profit_ratio": 0.5,
                "max_stop_loss_pct": -0.005,
                "trailing_stop_enabled": True,
                "trailing_stop_atr_multiplier": 1.5,
                "max_hold_minutes": 60,
            },
            "screener": {
                "polling_interval_sec": 120,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 2.0,
                "max_change_rate": 15.0,
                "max_price": 500000,
                "max_candidates": 40,
            },
            "risk": {
                "max_position_ratio": 0.1,
                "daily_max_loss_rate": -0.03,
                "max_consecutive_losses": 3,
                "daily_max_trades": 20,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 120,
                "max_concurrent_holdings": 3,
            },
            "guide": {
                "summary": "1분봉 기반 단기 스캘핑. 2개 이상 지표가 같은 방향을 보일 때 진입합니다.",
                "buyTiming": "RSI, MACD, VWAP, 거래량 신호가 동시에 강해질 때 매수. AI가 70% 이상 반대 의견 시 차단.",
                "holdTiming": "손절/익절/트레일링 청산 규칙을 우선 적용합니다.",
                "sellTiming": "익절 +1.0% / 최대 손절 -0.5% / 최대 보유 60분",
            },
        },
    },
    {
        "name": "swing_rsi_momentum_strategy",
        "display_name": "스윙 전략 (RSI 과매도 + 모멘텀)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "swing_rsi_momentum",
            "engine_type": "swing",
            "capital_allocation_pct": 0.2,
            "max_hold_days": 10,
            "take_profit_pct": 0.03,
            "soft_stop_pct": -0.05,
            "max_holdings": 5,
            "min_rsi_momentum_score": 40,
            "rsi_momentum": {
                "rsi_threshold": 30.0,
                "min_3m_performance": 0.0,
            },
            "risk": {
                "max_position_ratio": 0.12,
                "daily_max_loss_rate": -0.03,
                "max_consecutive_losses": 3,
                "daily_max_trades": 10,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 600,
                "max_concurrent_holdings": 5,
            },
            "guide": {
                "summary": (
                    "jabberw0ckee 전략(Reddit r/swingtrading) 국내 적용. "
                    "최근 3~12개월 고성과 모멘텀 주식이 RSI(14) < 30 과매도에 진입할 때 매수합니다. "
                    "Momentum Effect: 고성과주는 과매도 후 반드시 평균회귀합니다."
                ),
                "buyTiming": (
                    "15:40 장 마감 후 등락률/거래량 상위 80종목의 일봉 RSI를 계산합니다. "
                    "RSI<30 + 3개월 성과 양수 + 모멘텀 점수≥40인 종목을 후보로 등록. "
                    "다음 날 09:10~09:20에 진입 (VKOSPI 높으면 포지션 50% 축소)."
                ),
                "holdTiming": "매일 14:00에 청산 조건(익절/볼린저상단/RSI70/손절/기간만료)을 체크합니다.",
                "sellTiming": "익절 +3% / 볼린저 상단 도달 / RSI≥70(평균회귀 완료) / Soft Stop -5% / 최대 10거래일",
            },
        },
    },
    {
        "name": "swing_momentum_strategy",
        "display_name": "스윙 전략 (모멘텀)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "swing_momentum",
            "engine_type": "swing",
            "capital_allocation_pct": 0.3,
            "max_hold_days": 7,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "partial_take_profit_pct": 0.05,
            "partial_take_profit_ratio": 0.5,
            "no_reaction_days": 3,
            "max_holdings": 5,
            "momentum": {
                "volume_surge_ratio": 3.0,
                "breakout_lookback_days": 20,
                "golden_cross_fast": 5,
                "golden_cross_slow": 20,
                "min_candidates": 3,
                "scan_time_hour": 15,
                "scan_time_minute": 30,
            },
            "risk": {
                "max_position_ratio": 0.1,
                "daily_max_loss_rate": -0.03,
                "max_consecutive_losses": 3,
                "daily_max_trades": 10,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 600,
                "max_concurrent_holdings": 5,
            },
            "guide": {
                "summary": "거래량 폭발, 박스권 돌파, 이동평균 골든크로스 등 가격/거래량 기반 모멘텀 시그널로 스윙 매매를 수행합니다.",
                "buyTiming": "15:30에 당일 모멘텀 시그널을 스캔합니다. 거래량 3배 이상 + 양봉 + 추가 기술적 조건 충족 시 다음 날 09:45에 매수합니다.",
                "holdTiming": "매일 14시에 보유 종목의 현재가를 확인하여 손절/익절/기간만료 조건을 체크합니다.",
                "sellTiming": "손절 -5% / 익절 +10% / 최대 보유 7거래일 중 하나에 해당하면 매도합니다.",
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
    from sqlalchemy import delete
    await db.execute(delete(StrategyConfig))
    await db.commit()

    for seed in SEED_CONFIGS:
        db.add(StrategyConfig(**seed))
    await db.commit()
