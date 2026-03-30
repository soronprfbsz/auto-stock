"""기본 전략 설정 시드 데이터"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.model import StrategyConfig, TradingRule


def _build_rule_description(name: str, config: dict) -> str:
    """rule_config 값을 기반으로 매매 원칙 설명을 동적 생성"""
    if name == "기본 손절 규칙":
        pct = abs(config.get("max_stop_loss_pct", 0)) * 100
        atr = config.get("stop_loss_atr_multiplier", 0)
        return f"ATR×{atr} 기반 동적 손절. 최대 손절률 -{pct:.1f}% 제한."
    elif name == "일일 거래 제한":
        trades = config.get("daily_max_trades", 0)
        amount = config.get("daily_max_order_amount", 0) // 10000
        return f"일일 최대 {trades}건, 최대 주문금액 {amount}만원 제한."
    elif name == "포지션 크기 제한":
        ratio = config.get("max_position_ratio", 0) * 100
        losses = config.get("max_consecutive_losses", 0)
        return f"종목당 최대 총자산의 {ratio:.0f}% 투자. 연속 손실 {losses}회 시 당일 거래 중단."
    elif name == "RSI 과매수/과매도":
        period = config.get("period", 0)
        oversold = config.get("oversold", 0)
        overbought = config.get("overbought", 0)
        return f"RSI {period}기간, 과매도 {oversold} 이하 매수, 과매수 {overbought} 이상 매도 신호."
    elif name == "거래량 급증 감지":
        ma = config.get("ma_period", 0)
        threshold = config.get("threshold", 0)
        return f"{ma}일 평균 대비 {threshold:.0f}배 이상 거래량 급증 시 매수 신호 발생."
    return ""


SEED_CONFIGS = [
    {
        "name": "default_strategy",
        "display_name": "기본 전략 (중장기)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "default",
            "min_signal_count": 2,
            "indicators": {
                "rsi": {"period": 14},
                "macd": {"fast": 12, "slow": 26, "signal": 9},
                "moving_average": {"short_period": 20, "long_period": 60},
                "bollinger": {"period": 20, "num_std": 2.0},
            },
            "exit_rules": {
                "stop_loss_atr_multiplier": 2.0,
                "take_profit_atr_multiplier": 3.0,
                "max_stop_loss_pct": -0.05,
                "trailing_stop_enabled": False,
                "trailing_stop_atr_multiplier": 3.0,
            },
        },
    },
    {
        "name": "scalping_strategy",
        "display_name": "스캘핑 전략 (단기매매)",
        "category": "strategy",
        "is_active": True,
        "config": {
            "strategy_type": "scalping",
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
        },
    },
    {
        "name": "swing_strategy",
        "display_name": "스윙 전략 (공시 기반)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "swing",
            "max_hold_days": 10,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "position_ratio": 0.10,
            "max_holdings": 5,
            "min_ai_score": 18,
            "gap_limit_pct": 0.08,
            "dart_polling_interval_sec": 120,
            "guide": {
                "summary": "DART 공시(잠정실적, 수주, 자사주 매입 등)를 AI가 분석하여 1~2주 보유 스윙 매매를 수행합니다.",
                "buyTiming": "장 종료 후 16시에 당일 공시를 수집하고 AI가 25점 만점으로 점수화합니다. 18점 이상 종목을 다음 날 09:35에 매수합니다.",
                "holdTiming": "매일 14시에 보유 종목의 현재가를 확인하여 손절/익절/기간만료 조건을 체크합니다.",
                "sellTiming": "손절 -5% / 익절 +10% / 최대 보유 10거래일 중 하나에 해당하면 매도합니다.",
            },
        },
    },
    {
        "name": "default_risk",
        "display_name": "기본 리스크 관리",
        "category": "risk",
        "is_active": True,
        "config": {
            "max_position_ratio": 0.1,
            "daily_max_loss_rate": -0.03,
            "max_consecutive_losses": 3,
            "daily_max_trades": 20,
            "daily_max_order_amount": 10000000,
            "min_order_interval_sec": 300,
            "max_concurrent_holdings": 3,
        },
    },
]


SEED_RULES = [
    {
        "name": "기본 손절 규칙",
        "description": "",
        "rule_type": "risk",
        "rule_config": {"stop_loss_atr_multiplier": 1.5, "max_stop_loss_pct": -0.03},
        "priority": 1,
        "is_active": True,
    },
    {
        "name": "일일 거래 제한",
        "description": "",
        "rule_type": "risk",
        "rule_config": {"daily_max_trades": 20, "daily_max_order_amount": 10000000},
        "priority": 2,
        "is_active": True,
    },
    {
        "name": "포지션 크기 제한",
        "description": "",
        "rule_type": "position",
        "rule_config": {"max_position_ratio": 0.1, "max_consecutive_losses": 3},
        "priority": 3,
        "is_active": True,
    },
    {
        "name": "RSI 과매수/과매도",
        "description": "",
        "rule_type": "indicator",
        "rule_config": {"indicator": "rsi", "period": 9, "oversold": 20, "overbought": 80},
        "priority": 4,
        "is_active": True,
    },
    {
        "name": "거래량 급증 감지",
        "description": "",
        "rule_type": "indicator",
        "rule_config": {"indicator": "volume_ratio", "threshold": 3.0, "ma_period": 20},
        "priority": 5,
        "is_active": True,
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

    existing_rules = await db.execute(select(TradingRule.name))
    existing_rule_names = {r.name for r in existing_rules.all()}
    added = 0
    for seed in SEED_RULES:
        if seed["name"] not in existing_rule_names:
            rule_data = {**seed}
            rule_data["description"] = _build_rule_description(
                rule_data["name"], rule_data["rule_config"]
            )
            db.add(TradingRule(**rule_data))
            added += 1
    if added:
        await db.commit()


async def reset_to_defaults(db: AsyncSession) -> None:
    """전략 설정과 매매 원칙을 시스템 기본값으로 초기화"""
    # 기존 데이터 전부 삭제
    await db.execute(select(StrategyConfig).execution_options(synchronize_session="fetch"))
    from sqlalchemy import delete
    await db.execute(delete(StrategyConfig))
    await db.execute(delete(TradingRule))
    await db.commit()

    # 시드 데이터 다시 삽입
    for seed in SEED_CONFIGS:
        db.add(StrategyConfig(**seed))
    for seed in SEED_RULES:
        rule_data = {**seed}
        rule_data["description"] = _build_rule_description(
            rule_data["name"], rule_data["rule_config"]
        )
        db.add(TradingRule(**rule_data))
    await db.commit()
