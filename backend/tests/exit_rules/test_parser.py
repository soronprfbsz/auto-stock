"""exit_rules 파서 테스트 — flat 키 fallback + 새 구조 파싱"""

import pytest

from app.worker.trading.exit.parser import resolve_exit_config


class TestResolveNewStructure:
    """새 exit_rules 구조 파싱"""

    def test_new_structure_parsed_directly(self):
        config = {
            "exit_rules": {
                "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.03},
                "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.07},
                "partial_take_profit": {"is_enabled": False, "levels": []},
                "force_exit": {"is_enabled": True, "hour": 10, "minute": 0},
            }
        }
        result = resolve_exit_config(config, strategy_type="breakout")

        assert result.stop_loss.pct == -0.03
        assert result.take_profit.pct == 0.07
        assert result.force_exit.is_enabled is True
        assert result.force_exit.hour == 10

    def test_none_config_returns_default(self):
        result = resolve_exit_config(None)
        assert result.stop_loss.is_enabled is True
        assert result.stop_loss.pct == -0.05

    def test_empty_config_returns_default(self):
        result = resolve_exit_config({})
        assert result.stop_loss.is_enabled is True


class TestFlatKeyFallbackScalping:
    """스캘핑 기존 exit_rules 중첩 구조 fallback"""

    def test_scalping_flat_keys(self):
        config = {
            "strategy_type": "scalping",
            "exit_rules": {
                "stop_loss_atr_multiplier": 2.0,
                "take_profit_atr_multiplier": 2.0,
                "take_profit_pct": 0.02,
                "partial_take_profit_pct": 0.01,
                "partial_take_profit_ratio": 0.4,
                "min_stop_loss_pct": -0.01,
                "max_stop_loss_pct": -0.02,
                "trailing_stop_enabled": True,
                "trailing_stop_atr_multiplier": 1.5,
                "max_hold_minutes": 12,
            },
        }
        result = resolve_exit_config(config, strategy_type="scalping")

        assert result.stop_loss.mode == "atr"
        assert result.stop_loss.atr_multiplier == 2.0
        assert result.stop_loss.min_pct == -0.01
        assert result.stop_loss.max_pct == -0.02
        assert result.take_profit.pct == 0.02
        assert result.partial_take_profit.is_enabled is True
        assert len(result.partial_take_profit.levels) == 1
        assert result.partial_take_profit.levels[0].pct == 0.01
        assert result.partial_take_profit.levels[0].sell_ratio == 0.4
        assert result.trailing_stop.is_enabled is True
        assert result.trailing_stop.atr_multiplier == 1.5
        assert result.max_hold.is_enabled is True
        assert result.max_hold.mode == "minutes"
        assert result.max_hold.value == 12


class TestFlatKeyFallbackDaytrading:
    """데이트레이딩 기존 exit_rules 중첩 구조 fallback"""

    def test_daytrading_flat_keys(self):
        config = {
            "strategy_type": "daytrading",
            "exit_rules": {
                "stop_loss_pct": -0.022,
                "fast_fail_minutes": 3,
                "take_profit_1_pct": 0.025,
                "take_profit_1_ratio": 0.5,
                "take_profit_2_pct": 0.045,
            },
        }
        result = resolve_exit_config(config, strategy_type="daytrading")

        assert result.stop_loss.mode == "fixed"
        assert result.stop_loss.pct == -0.022
        assert result.take_profit.pct == 0.045  # take_profit_2_pct
        assert result.partial_take_profit.is_enabled is True
        assert result.partial_take_profit.levels[0].pct == 0.025
        assert result.partial_take_profit.levels[0].sell_ratio == 0.5
        assert result.fast_fail.is_enabled is True
        assert result.fast_fail.minutes == 3


class TestFlatKeyFallbackSwing:
    """스윙 flat 키 fallback"""

    def test_swing_flat_keys(self):
        config = {
            "strategy_type": "swing",
            "max_hold_days": 10,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "partial_take_profit_pct": 0.06,
            "partial_take_profit_ratio": 0.5,
            "no_reaction_days": 3,
        }
        result = resolve_exit_config(config, strategy_type="swing")

        assert result.stop_loss.pct == -0.05
        assert result.take_profit.pct == 0.10
        assert result.partial_take_profit.is_enabled is True
        assert result.partial_take_profit.levels[0].pct == 0.06
        assert result.max_hold.is_enabled is True
        assert result.max_hold.mode == "days"
        assert result.max_hold.value == 10
        assert result.no_reaction.is_enabled is True
        assert result.no_reaction.days == 3


class TestFlatKeyFallbackClosingPrice:
    """종가매매 flat 키 fallback"""

    def test_closing_price_flat_keys(self):
        config = {
            "strategy_type": "closing_price",
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.05,
            "morning_exit_hour": 10,
            "morning_exit_minute": 0,
        }
        result = resolve_exit_config(config, strategy_type="closing_price")

        assert result.stop_loss.pct == -0.05
        assert result.take_profit.pct == 0.05
        assert result.force_exit.is_enabled is True
        assert result.force_exit.hour == 10
        assert result.force_exit.minute == 0
        assert result.partial_take_profit.is_enabled is False


class TestFlatKeyFallbackPullback:
    """눌림목 flat 키 fallback (partial_exit_levels 배열)"""

    def test_pullback_flat_keys(self):
        config = {
            "strategy_type": "pullback",
            "stop_loss_pct": -0.04,
            "take_profit_pct": 0.05,
            "partial_exit_levels": [0.02, 0.04, 0.05],
            "morning_exit_hour": 10,
            "morning_exit_minute": 30,
        }
        result = resolve_exit_config(config, strategy_type="pullback")

        assert result.stop_loss.pct == -0.04
        assert result.take_profit.pct == 0.05
        assert result.partial_take_profit.is_enabled is True
        assert len(result.partial_take_profit.levels) == 3
        assert result.partial_take_profit.levels[0].pct == 0.02
        assert result.partial_take_profit.levels[2].sell_ratio == 1.0  # 마지막 단계 전량
        assert result.force_exit.is_enabled is True
        assert result.force_exit.hour == 10
        assert result.force_exit.minute == 30


class TestFlatKeyFallbackBreakout:
    """돌파추격 flat 키 fallback"""

    def test_breakout_flat_keys(self):
        config = {
            "strategy_type": "breakout",
            "stop_loss_pct": -0.03,
            "take_profit_pct": 0.07,
            "morning_exit_hour": 10,
            "morning_exit_minute": 0,
        }
        result = resolve_exit_config(config, strategy_type="breakout")

        assert result.stop_loss.pct == -0.03
        assert result.take_profit.pct == 0.07
        assert result.force_exit.is_enabled is True
