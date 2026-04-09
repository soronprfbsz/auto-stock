"""exit_rules 스키마 테스트"""

import pytest

from app.worker.trading.exit.schema import (
    ExitRulesConfig,
    ForceExitConfig,
    MaxHoldConfig,
    PartialLevel,
    PartialTakeProfitConfig,
    StopLossConfig,
    TakeProfitConfig,
    TrailingStopConfig,
)


class TestExitRulesConfig:
    """ExitRulesConfig 기본 동작"""

    def test_default_creates_valid_config(self):
        config = ExitRulesConfig()
        assert config.stop_loss.is_enabled is True
        assert config.take_profit.is_enabled is True
        assert config.partial_take_profit.is_enabled is False
        assert config.trailing_stop.is_enabled is False
        assert config.max_hold.is_enabled is False
        assert config.force_exit.is_enabled is False

    def test_from_dict_full_structure(self):
        raw = {
            "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.03},
            "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.07},
            "partial_take_profit": {
                "is_enabled": True,
                "levels": [
                    {"pct": 0.02, "sell_ratio": 0.33},
                    {"pct": 0.04, "sell_ratio": 0.33},
                    {"pct": 0.05, "sell_ratio": 1.0},
                ],
            },
            "trailing_stop": {"is_enabled": False},
            "max_hold": {"is_enabled": True, "mode": "days", "value": 10},
            "no_reaction": {"is_enabled": True, "days": 3},
            "fast_fail": {"is_enabled": False},
            "force_exit": {"is_enabled": True, "hour": 10, "minute": 30},
            "custom": {"rsi_exit": 70},
        }
        config = ExitRulesConfig.model_validate(raw)

        assert config.stop_loss.pct == -0.03
        assert config.take_profit.pct == 0.07
        assert len(config.partial_take_profit.levels) == 3
        assert config.partial_take_profit.levels[0].pct == 0.02
        assert config.max_hold.mode == "days"
        assert config.max_hold.value == 10
        assert config.no_reaction.is_enabled is True
        assert config.force_exit.hour == 10
        assert config.custom == {"rsi_exit": 70}

    def test_partial_level_order(self):
        levels = [
            PartialLevel(pct=0.01, sell_ratio=0.4),
            PartialLevel(pct=0.02, sell_ratio=1.0),
        ]
        ptp = PartialTakeProfitConfig(is_enabled=True, levels=levels)
        assert ptp.levels[0].pct < ptp.levels[1].pct

    def test_stop_loss_atr_mode(self):
        sl = StopLossConfig(
            is_enabled=True,
            mode="atr",
            atr_multiplier=2.0,
            min_pct=-0.01,
            max_pct=-0.03,
        )
        assert sl.mode == "atr"
        assert sl.atr_multiplier == 2.0

    def test_max_hold_minutes(self):
        mh = MaxHoldConfig(is_enabled=True, mode="minutes", value=12)
        assert mh.mode == "minutes"
        assert mh.value == 12

    def test_custom_field_accepts_any_dict(self):
        config = ExitRulesConfig(custom={"vwap_exit": True, "rsi_threshold": 70})
        assert config.custom["vwap_exit"] is True
