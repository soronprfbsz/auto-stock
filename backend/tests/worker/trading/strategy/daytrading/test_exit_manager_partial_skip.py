"""DayTradingExitManager 분할익절 ↔ 전량 익절 동시 도달 시 단번에 전량 매도되는지 검증.

2026-04-27: pullback 옵션 B와 동일하게, 시초가 갭 등으로 분할 임계와 전량 임계를 한 번에
넘기면 분할(40%)을 건너뛰고 full_tp(전량)로 직행해야 의도와 일치.
"""

from app.worker.trading.strategy.daytrading.exit_manager import DayTradingExitManager


def _make_manager() -> DayTradingExitManager:
    return DayTradingExitManager(
        config={
            "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022},
            "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
            "partial_take_profit": {
                "is_enabled": True,
                "levels": [{"pct": 0.025, "sell_ratio": 0.4}],
            },
            "fast_fail": {"is_enabled": False},
        }
    )


def _setup(mgr: DayTradingExitManager, code: str = "000001", buy: int = 10000) -> None:
    mgr.record_entry(code, buy)


def test_partial_only_when_below_full_tp():
    """pnl이 분할 임계 이상 + 전량 임계 미달이면 분할(40%)."""
    mgr = _make_manager()
    code = "000001"
    _setup(mgr, code)

    # +3% — 분할 2.5% 도달, 전량 4.5% 미달
    sig = mgr.check_exit(code, current_price=10300, buy_price=10000)

    assert sig is not None
    assert sig.reason == "partial_tp"
    assert sig.sell_ratio == 0.4


def test_skip_partial_when_full_tp_reached():
    """pnl이 전량 임계도 도달했으면 분할 건너뛰고 full_tp 직행."""
    mgr = _make_manager()
    code = "000001"
    _setup(mgr, code)

    # +5% — 분할·전량 둘 다 도달 → full_tp만 발동
    sig = mgr.check_exit(code, current_price=10500, buy_price=10000)

    assert sig is not None
    assert sig.reason == "full_tp"
    assert sig.sell_ratio == 1.0


def test_skip_partial_when_gap_far_above_full_tp():
    """시초가 갭 +10% 케이스 — 분할 건너뛰고 full_tp."""
    mgr = _make_manager()
    code = "000001"
    _setup(mgr, code)

    sig = mgr.check_exit(code, current_price=11000, buy_price=10000)

    assert sig is not None
    assert sig.reason == "full_tp"


def test_partial_first_then_full_tp_on_continued_rise():
    """분할 임계만 도달 → partial → 이후 전량 임계 도달 → full_tp 잔여."""
    mgr = _make_manager()
    code = "000001"
    _setup(mgr, code)

    sig1 = mgr.check_exit(code, current_price=10300, buy_price=10000)  # +3% partial
    sig2 = mgr.check_exit(code, current_price=10500, buy_price=10000)  # +5% full_tp

    assert sig1 is not None and sig1.reason == "partial_tp"
    assert sig2 is not None and sig2.reason == "full_tp"
