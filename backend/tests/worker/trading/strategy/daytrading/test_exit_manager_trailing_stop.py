"""DayTradingExitManager 트레일링 익절(되밀림 보호) 단위 테스트.

2026-06-01 백테스트 근거: 큰 승자는 익절선을 한참 지나 달리고, 익절선 도달
전 되밀려 손실로 가는 중간 승자를 트레일링으로 구제하는 것이 핵심 가치.
설계: 진입 후 최고 수익률(_max_pnl_pct)이 activation_pct 이상 도달한 적 있고,
그 고점에서 drop_pct 이상 되밀리면 잔량 청산(sell_ratio=1.0).
"""

from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy.daytrading.exit_manager import DayTradingExitManager

BUY_TIME = datetime(2026, 4, 28, 4, 0, 0, tzinfo=timezone.utc)


def _manager(trailing: dict | None = {"is_enabled": True, "activation_pct": 0.025, "drop_pct": 0.015}):
    config = {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
        "partial_take_profit": {"is_enabled": True, "levels": [{"pct": 0.025, "sell_ratio": 0.4}]},
        "fast_fail": {"is_enabled": False},
    }
    if trailing is not None:
        config["trailing_stop"] = trailing
    return DayTradingExitManager(config=config)


def _setup(mgr, code="000001"):
    mgr.record_entry(code, 10000)
    mgr._entry_times[code] = BUY_TIME
    return code


def test_trailing_fires_after_peak_then_giveback():
    """고점 +3.0%(분할 발동) 후 +1.4%로 되밀림(1.6%≥drop 1.5%) → trailing_stop 잔량 청산."""
    mgr = _manager()
    code = _setup(mgr)
    # 고점 도달 — 분할 익절 발동 + _max_pnl_pct=0.03 래치
    sig1 = mgr.check_exit(code, 10300, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=10))
    assert sig1 is not None and sig1.reason == "partial_tp"
    # 되밀림 — 고점 3.0%에서 1.4%로 1.6% 되밀림
    sig2 = mgr.check_exit(code, 10140, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=11))
    assert sig2 is not None, "트레일링 미발동"
    assert sig2.reason == "trailing_stop"
    assert sig2.sell_ratio == 1.0  # 잔량 전량 청산


def test_trailing_not_fired_when_peak_below_activation():
    """고점이 activation(2.5%) 미만이면 되밀려도 트레일링 미발동."""
    mgr = _manager()
    code = _setup(mgr)
    # 고점 +2.0% (< activation 2.5%, 분할도 미발동)
    sig1 = mgr.check_exit(code, 10200, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=10))
    assert sig1 is None
    # +0.3%로 1.7% 되밀림 — 그러나 고점이 activation 미만 → 트레일링 없음
    sig2 = mgr.check_exit(code, 10030, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=11))
    assert sig2 is None, f"activation 미만인데 발동: {sig2.reason if sig2 else None}"


def test_trailing_not_fired_when_giveback_below_drop():
    """되밀림이 drop(1.5%) 미만이면 미발동."""
    mgr = _manager()
    code = _setup(mgr)
    sig1 = mgr.check_exit(code, 10300, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=10))
    assert sig1 is not None and sig1.reason == "partial_tp"
    # 고점 3.0% → 2.0%, 되밀림 1.0% (< drop 1.5%)
    sig2 = mgr.check_exit(code, 10200, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=11))
    assert sig2 is None, f"drop 미만인데 발동: {sig2.reason if sig2 else None}"


def test_trailing_disabled_by_config():
    """trailing_stop 미설정이면 큰 되밀림에도 트레일링 미발동."""
    mgr = _manager(trailing=None)
    code = _setup(mgr)
    sig1 = mgr.check_exit(code, 10300, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=10))
    assert sig1 is not None and sig1.reason == "partial_tp"
    # 고점 3.0% → 1.0% (2.0% 되밀림)인데 트레일링 비활성
    sig2 = mgr.check_exit(code, 10100, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=11))
    assert sig2 is None or sig2.reason != "trailing_stop"


def test_trailing_disabled_when_activation_zero():
    """is_enabled=True여도 activation_pct=0이면 비활성(가드)."""
    mgr = _manager(trailing={"is_enabled": True, "activation_pct": 0.0, "drop_pct": 0.015})
    code = _setup(mgr)
    sig1 = mgr.check_exit(code, 10300, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=10))
    assert sig1 is not None and sig1.reason == "partial_tp"
    sig2 = mgr.check_exit(code, 10100, 10000, intraday_vwap=0, now=BUY_TIME + timedelta(minutes=11))
    assert sig2 is None or sig2.reason != "trailing_stop"
