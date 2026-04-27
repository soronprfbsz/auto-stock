"""DayTradingExitManager.check_exit() vwap_exit 분기 — Fix D 단위 테스트.

2026-04-27 거래일에 매수 22초 만에 vwap_exit으로 매도된 케이스(078150)가 관찰되어
적용한 fix:
  - Fix D-B: 매수 후 5분(`_vwap_exit_grace_minutes`) 그레이스 — 그 사이 vwap_exit 미발동
  - Fix D-A: confirm_count를 봉(분) 단위로 — 같은 분 내 여러 tick 호출은 1만 carry
"""

from datetime import datetime, timedelta, timezone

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


def _setup_below_vwap_below_low(mgr: DayTradingExitManager, code: str, buy_time: datetime) -> None:
    """vwap_exit 발동 조건 충족: 현재가 < VWAP, 현재가 < recent_low."""
    mgr.record_entry(code, 10000)
    mgr._entry_times[code] = buy_time  # 그레이스 검증용 시각 고정
    mgr.update_candle_low(code, [9970, 9980, 9990])  # recent_low = 9970


def test_vwap_exit_blocked_during_grace_period():
    """매수 후 5분 미만이면 vwap_exit 발동 안 함 (Fix D-B)."""
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 4, 28, 4, 0, 0, tzinfo=timezone.utc)
    _setup_below_vwap_below_low(mgr, code, buy_time)

    # 4분 경과, 같은 분 안 두 번 호출
    now1 = buy_time + timedelta(minutes=4, seconds=0)
    now2 = buy_time + timedelta(minutes=4, seconds=20)
    sig1 = mgr.check_exit(code, 9950, 10000, intraday_vwap=10010, now=now1)
    sig2 = mgr.check_exit(code, 9950, 10000, intraday_vwap=10010, now=now2)

    assert sig1 is None, f"그레이스 중 발동: {sig1.reason if sig1 else None}"
    assert sig2 is None, f"그레이스 중 발동: {sig2.reason if sig2 else None}"


def test_vwap_exit_confirm_does_not_increment_within_same_minute():
    """그레이스 통과 후 같은 분 내 여러 tick 호출은 confirm 1만 carry (Fix D-A)."""
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 4, 28, 4, 0, 0, tzinfo=timezone.utc)
    _setup_below_vwap_below_low(mgr, code, buy_time)

    # 그레이스 통과 (10분 후) — 같은 분에 5번 호출
    base = buy_time + timedelta(minutes=10, seconds=0)
    sigs = [
        mgr.check_exit(code, 9950, 10000, intraday_vwap=10010, now=base + timedelta(seconds=s))
        for s in (0, 5, 10, 30, 45)
    ]

    assert all(s is None for s in sigs), f"같은 분에 발동: {[s.reason for s in sigs if s]}"
    # 5회 호출 후 confirm_count는 1이어야 함
    assert mgr._vwap_exit_confirm_count[code] == 1


def test_vwap_exit_fires_after_two_distinct_minutes():
    """그레이스 통과 후 서로 다른 두 분에 조건 충족 → vwap_exit 발동."""
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 4, 28, 4, 0, 0, tzinfo=timezone.utc)
    _setup_below_vwap_below_low(mgr, code, buy_time)

    # 그레이스 통과 + 분 1
    sig1 = mgr.check_exit(code, 9950, 10000, intraday_vwap=10010, now=buy_time + timedelta(minutes=10))
    # 분 2
    sig2 = mgr.check_exit(code, 9950, 10000, intraday_vwap=10010, now=buy_time + timedelta(minutes=11))

    assert sig1 is None
    assert sig2 is not None and sig2.reason == "vwap_exit"


def test_vwap_exit_resets_when_price_recovers_above_vwap():
    """현재가가 VWAP 위로 복귀하면 confirm_count 리셋."""
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 4, 28, 4, 0, 0, tzinfo=timezone.utc)
    _setup_below_vwap_below_low(mgr, code, buy_time)

    # 그레이스 통과 + 분 1: VWAP 아래 + 저점 아래 → confirm=1
    mgr.check_exit(code, 9950, 10000, intraday_vwap=10010, now=buy_time + timedelta(minutes=10))
    assert mgr._vwap_exit_confirm_count[code] == 1

    # 분 2: VWAP 위로 복귀 → 리셋
    mgr.check_exit(code, 10020, 10000, intraday_vwap=10010, now=buy_time + timedelta(minutes=11))
    assert mgr._vwap_exit_confirm_count[code] == 0


def test_stop_loss_fires_even_during_grace():
    """그레이스 가드는 vwap_exit에만 적용. stop_loss는 즉시 발동해야 함."""
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 4, 28, 4, 0, 0, tzinfo=timezone.utc)
    _setup_below_vwap_below_low(mgr, code, buy_time)

    # 매수 후 30초, 가격 -3% 폭락 → stop_loss는 발동
    sig = mgr.check_exit(code, 9700, 10000, intraday_vwap=10010, now=buy_time + timedelta(seconds=30))

    assert sig is not None
    assert sig.reason == "stop_loss"
