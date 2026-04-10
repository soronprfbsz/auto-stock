"""exit_rules 밸리데이터 테스트"""

import pytest

from app.worker.trading.exit.schema import (
    ExitRulesConfig,
    FastFailConfig,
    ForceExitConfig,
    MaxHoldConfig,
    PartialLevel,
    PartialTakeProfitConfig,
    StopLossConfig,
    TakeProfitConfig,
    TrailingStopConfig,
)
from app.worker.trading.exit.validator import validate_exit_rules


class TestStopLossValidation:
    def test_disabled_stop_loss_warns(self):
        config = ExitRulesConfig(stop_loss=StopLossConfig(is_enabled=False))
        warnings, errors = validate_exit_rules(config)
        assert any("손절이 비활성화" in w for w in warnings)
        assert not errors

    def test_valid_fixed_stop_loss(self):
        config = ExitRulesConfig(stop_loss=StopLossConfig(pct=-0.05))
        warnings, errors = validate_exit_rules(config)
        assert not errors

    def test_stop_loss_out_of_range(self):
        config = ExitRulesConfig(stop_loss=StopLossConfig(pct=-0.50))
        warnings, errors = validate_exit_rules(config)
        assert any("손절 비율" in e for e in errors)

    def test_positive_stop_loss_rejected(self):
        config = ExitRulesConfig(stop_loss=StopLossConfig(pct=0.05))
        warnings, errors = validate_exit_rules(config)
        assert any("손절 비율" in e for e in errors)

    def test_atr_stop_loss_zero_multiplier(self):
        config = ExitRulesConfig(stop_loss=StopLossConfig(mode="atr", atr_multiplier=0))
        warnings, errors = validate_exit_rules(config)
        assert any("ATR 손절 배수" in e for e in errors)


class TestTakeProfitValidation:
    def test_disabled_take_profit_warns(self):
        config = ExitRulesConfig(take_profit=TakeProfitConfig(is_enabled=False))
        warnings, errors = validate_exit_rules(config)
        assert any("익절이 비활성화" in w for w in warnings)

    def test_take_profit_out_of_range(self):
        config = ExitRulesConfig(take_profit=TakeProfitConfig(pct=0.60))
        warnings, errors = validate_exit_rules(config)
        assert any("익절 비율" in e for e in errors)

    def test_negative_take_profit_rejected(self):
        config = ExitRulesConfig(take_profit=TakeProfitConfig(pct=-0.05))
        warnings, errors = validate_exit_rules(config)
        assert any("익절 비율" in e for e in errors)


class TestPartialTakeProfitValidation:
    def test_enabled_but_empty_levels(self):
        config = ExitRulesConfig(partial_take_profit=PartialTakeProfitConfig(is_enabled=True, levels=[]))
        warnings, errors = validate_exit_rules(config)
        assert any("단계가 비어" in e for e in errors)

    def test_level_pct_out_of_range(self):
        config = ExitRulesConfig(
            partial_take_profit=PartialTakeProfitConfig(
                is_enabled=True,
                levels=[PartialLevel(pct=0.60, sell_ratio=0.5)],
            )
        )
        warnings, errors = validate_exit_rules(config)
        assert any("비율 범위 초과" in e for e in errors)

    def test_sell_ratio_out_of_range(self):
        config = ExitRulesConfig(
            partial_take_profit=PartialTakeProfitConfig(
                is_enabled=True,
                levels=[PartialLevel(pct=0.02, sell_ratio=1.5)],
            )
        )
        warnings, errors = validate_exit_rules(config)
        assert any("매도 비율 범위 초과" in e for e in errors)

    def test_non_ascending_pcts_warns(self):
        config = ExitRulesConfig(
            partial_take_profit=PartialTakeProfitConfig(
                is_enabled=True,
                levels=[
                    PartialLevel(pct=0.04, sell_ratio=0.33),
                    PartialLevel(pct=0.02, sell_ratio=1.0),
                ],
            )
        )
        warnings, errors = validate_exit_rules(config)
        assert any("오름차순" in w for w in warnings)

    def test_valid_levels_pass(self):
        config = ExitRulesConfig(
            partial_take_profit=PartialTakeProfitConfig(
                is_enabled=True,
                levels=[
                    PartialLevel(pct=0.02, sell_ratio=0.33),
                    PartialLevel(pct=0.04, sell_ratio=0.33),
                    PartialLevel(pct=0.05, sell_ratio=1.0),
                ],
            )
        )
        warnings, errors = validate_exit_rules(config)
        assert not errors


class TestMaxHoldValidation:
    def test_zero_value_rejected(self):
        config = ExitRulesConfig(max_hold=MaxHoldConfig(is_enabled=True, mode="days", value=0))
        warnings, errors = validate_exit_rules(config)
        assert any("0보다 커야" in e for e in errors)

    def test_days_over_limit(self):
        config = ExitRulesConfig(max_hold=MaxHoldConfig(is_enabled=True, mode="days", value=400))
        warnings, errors = validate_exit_rules(config)
        assert any("365일" in e for e in errors)

    def test_minutes_over_limit(self):
        config = ExitRulesConfig(max_hold=MaxHoldConfig(is_enabled=True, mode="minutes", value=2000))
        warnings, errors = validate_exit_rules(config)
        assert any("1440분" in e for e in errors)


class TestForceExitValidation:
    def test_invalid_hour(self):
        config = ExitRulesConfig(force_exit=ForceExitConfig(is_enabled=True, hour=25, minute=0))
        warnings, errors = validate_exit_rules(config)
        assert any("시각(시)" in e for e in errors)

    def test_invalid_minute(self):
        config = ExitRulesConfig(force_exit=ForceExitConfig(is_enabled=True, hour=10, minute=70))
        warnings, errors = validate_exit_rules(config)
        assert any("시각(분)" in e for e in errors)


class TestFastFailValidation:
    def test_zero_minutes_rejected(self):
        config = ExitRulesConfig(fast_fail=FastFailConfig(is_enabled=True, minutes=0))
        warnings, errors = validate_exit_rules(config)
        assert any("0보다 커야" in e for e in errors)


class TestTrailingStopValidation:
    def test_zero_atr_rejected(self):
        config = ExitRulesConfig(trailing_stop=TrailingStopConfig(is_enabled=True, atr_multiplier=0))
        warnings, errors = validate_exit_rules(config)
        assert any("ATR 배수" in e for e in errors)


class TestFullValidation:
    """복합 시나리오"""

    def test_valid_swing_config_no_errors(self):
        config = ExitRulesConfig(
            stop_loss=StopLossConfig(pct=-0.05),
            take_profit=TakeProfitConfig(pct=0.10),
            partial_take_profit=PartialTakeProfitConfig(
                is_enabled=True,
                levels=[PartialLevel(pct=0.06, sell_ratio=0.5)],
            ),
            max_hold=MaxHoldConfig(is_enabled=True, mode="days", value=10),
        )
        warnings, errors = validate_exit_rules(config)
        assert not errors

    def test_valid_scalping_config_no_errors(self):
        config = ExitRulesConfig(
            stop_loss=StopLossConfig(mode="atr", atr_multiplier=2.0, min_pct=-0.01, max_pct=-0.02),
            take_profit=TakeProfitConfig(pct=0.02),
            partial_take_profit=PartialTakeProfitConfig(
                is_enabled=True,
                levels=[PartialLevel(pct=0.01, sell_ratio=0.4)],
            ),
            trailing_stop=TrailingStopConfig(is_enabled=True, atr_multiplier=1.5),
            max_hold=MaxHoldConfig(is_enabled=True, mode="minutes", value=12),
        )
        warnings, errors = validate_exit_rules(config)
        assert not errors
