from datetime import datetime, timedelta, timezone

import pytest

from app.worker.trading.strategy.scalping.exit_manager import ExitManager


@pytest.fixture
def manager():
    return ExitManager(
        config={
            "stop_loss_atr_multiplier": 2.0,
            "take_profit_atr_multiplier": 2.0,
            "min_stop_loss_pct": -0.01,
            "max_stop_loss_pct": -0.02,
            "trailing_stop_enabled": True,
            "trailing_stop_atr_multiplier": 2.5,
        }
    )


def test_stop_loss_triggered(manager):
    signal = manager.check_exit("005930", current_price=9800, buy_price=10000, atr=100.0)
    assert signal is not None
    assert signal.reason == "stop_loss"


def test_take_profit_triggered(manager):
    signal = manager.check_exit("005930", current_price=10300, buy_price=10000, atr=100.0)
    assert signal is not None
    assert signal.reason == "take_profit"


def test_no_exit_in_range(manager):
    signal = manager.check_exit("005930", current_price=10050, buy_price=10000, atr=100.0)
    assert signal is None


def test_max_stop_loss_caps_wide_atr(manager):
    signal = manager.check_exit("005930", current_price=9790, buy_price=10000, atr=5000.0)
    assert signal is not None
    assert signal.reason == "stop_loss"


def test_min_stop_loss_prevents_too_fast_atr_stop(manager):
    signal = manager.check_exit("005930", current_price=9920, buy_price=10000, atr=10.0)
    assert signal is None

    signal = manager.check_exit("005930", current_price=9890, buy_price=10000, atr=10.0)
    assert signal is not None
    assert signal.reason == "stop_loss"


def test_trailing_stop_updates_high(manager):
    # high_watermark = 11000, trailing_stop = 11000 - (100 * 2.5) = 10750
    # current_price(10800) > buy_price(10000) 이고 current_price <= trailing_stop(10750) 이어야 하므로
    # take_profit = 10000 + (100 * 2.0) = 10200 을 넘지 않으면서 트레일링 스탑 조건 충족
    # high=11500, trailing_stop=11500-250=11250, current=10200+1=10201 -> take_profit 발동
    # 해결: take_profit 미발동 + trailing_stop 발동을 위해 ATR을 낮게, high_watermark를 높게 설정
    # atr=50: take_profit=10000+100=10100, trailing_stop=11000-(50*2.5)=10875
    # current=10876 -> take_profit(10100) 이상이므로 take_profit 발동... 다른 접근 필요
    # high=12000, trailing_stop=12000-(100*2.5)=11750, current=10100 -> stop_loss 먼저
    # 결론: take_profit 미발동을 위해 current를 buy~take_profit 사이에 두고 trailing_stop 하한 이하로
    # buy=10000, atr=100, take_profit=10200, trailing_stop=high-(100*2.5)
    # current < take_profit(10200) 이면서 current > buy(10000) 이고 current <= trailing_stop
    # high=10800이면 trailing_stop=10800-250=10550, current=10100 이 조건 충족
    manager.update_trailing("005930", current_price=10500)
    manager.update_trailing("005930", current_price=10800)
    manager._partial_done.add("005930")
    # trailing_stop = 10800 - (100 * 2.5) = 10550
    # current_price(10100) > buy_price(10000), current_price < take_profit(10200), current_price <= trailing_stop(10550)
    signal = manager.check_exit("005930", current_price=10100, buy_price=10000, atr=100.0)
    assert signal is not None
    assert signal.reason == "trailing_stop"


def test_trailing_stop_requires_partial_take_profit_first(manager):
    manager.update_trailing("005930", current_price=10800)

    signal = manager.check_exit("005930", current_price=10100, buy_price=10000, atr=100.0)

    assert signal is None


def test_trailing_stop_not_triggered_below_buy_price(manager):
    manager.update_trailing("005930", current_price=10500)
    # stop_loss는 최소 -1%, 최대 -2% 범위에서 결정됨
    signal = manager.check_exit("005930", current_price=9800, buy_price=10000, atr=100.0)
    # Below buy price = stop_loss, not trailing stop
    assert signal is not None
    assert signal.reason == "stop_loss"


def test_trailing_stop_requires_net_profit_after_costs(manager):
    manager.update_trailing("005930", current_price=2760)
    signal = manager.check_exit("005930", current_price=2725, buy_price=2720, atr=10.0)
    assert signal is None


def test_take_profit_requires_net_profit_after_costs(manager):
    low_target_manager = ExitManager(
        config={
            "take_profit_pct": 0.001,
            "partial_take_profit_pct": 0.0,
            "min_stop_loss_pct": -0.01,
            "max_stop_loss_pct": -0.02,
        }
    )
    signal = low_target_manager.check_exit("005930", current_price=10010, buy_price=10000, atr=100.0)
    assert signal is None


def test_fast_fail_triggers_after_configured_minutes_when_net_loss():
    fast_fail_manager = ExitManager(
        config={
            "fast_fail": {"is_enabled": True, "minutes": 3, "threshold_pct": 0.0},
            "stop_loss": {
                "is_enabled": True,
                "mode": "atr",
                "atr_multiplier": 2.0,
                "min_pct": -0.008,
                "max_pct": -0.013,
            },
            "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.02},
        }
    )
    fast_fail_manager.record_entry("005930")
    fast_fail_manager._entry_times["005930"] = datetime.now(timezone.utc) - timedelta(minutes=3, seconds=1)

    signal = fast_fail_manager.check_exit("005930", current_price=9990, buy_price=10000, atr=20.0, quantity=10)

    assert signal is not None
    assert signal.reason == "fast_fail"


def test_clear_removes_watermark(manager):
    manager.update_trailing("005930", current_price=10800)
    manager.clear("005930")
    assert "005930" not in manager._high_watermarks


def test_zero_atr_returns_none(manager):
    signal = manager.check_exit("005930", current_price=9950, buy_price=10000, atr=0)
    assert signal is None

    signal = manager.check_exit("005930", current_price=9890, buy_price=10000, atr=0)
    assert signal is not None
    assert signal.reason == "stop_loss"
