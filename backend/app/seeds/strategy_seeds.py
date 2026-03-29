"""기본 전략 설정 시드 데이터"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.setting.model import StrategyConfig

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
                "rsi": {"period": 9, "oversold": 20, "overbought": 80},
                "macd": {"fast": 5, "slow": 13, "signal": 8},
                "vwap": {"min_bars": 5, "deviation_threshold": 2.0},
                "volume_ratio": {"ma_period": 20, "threshold": 3.0},
                "atr": {"period": 14},
            },
            "exit_rules": {
                "stop_loss_atr_multiplier": 1.5,
                "take_profit_atr_multiplier": 2.0,
                "max_stop_loss_pct": -0.03,
                "trailing_stop_enabled": True,
                "trailing_stop_atr_multiplier": 2.5,
            },
            "screener": {
                "polling_interval_sec": 300,
                "min_volume_change_rate": 100.0,
                "min_change_rate": 2.0,
                "max_change_rate": 15.0,
                "max_price": 500000,
                "max_candidates": 40,
            },
        },
    },
    {
        "name": "default_risk",
        "display_name": "기본 리스크 관리",
        "category": "risk",
        "is_active": True,
        "config": {
            "max_position_ratio": 0.2,
            "daily_max_loss_rate": -0.03,
            "max_consecutive_losses": 3,
            "daily_max_trades": 20,
            "daily_max_order_amount": 10000000,
            "min_order_interval_sec": 300,
        },
    },
]


async def seed_strategy_configs(db: AsyncSession) -> None:
    """기본 전략 설정이 없으면 시드 데이터 삽입"""
    result = await db.execute(select(StrategyConfig).limit(1))
    if result.scalar_one_or_none():
        return
    for seed in SEED_CONFIGS:
        db.add(StrategyConfig(**seed))
    await db.commit()
