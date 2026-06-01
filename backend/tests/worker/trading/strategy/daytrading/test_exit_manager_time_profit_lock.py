"""DayTradingExitManager 시간 기반 익절 마감(time_profit_lock) 단위 테스트.

2026-06-01 give-back 분석 근거: 오전~정오 고점을 만든 포지션이 오후에 VWAP 아래로
되밀려 vwap_exit/손절로 닫히는 구조(real cf: time 14:00 익절 마감 +3.94%p, 승자 무손상).
설계: 컷오프(기본 14:00 KST) 이후, 수익 중(pnl > min_pnl_pct)인 포지션을 100% 청산.
진입 차단(blackout 14:00)과 대칭. 손절·전량익절(+4.5%)은 우선순위가 높아 보존.
"""

from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy.daytrading.exit_manager import DayTradingExitManager

BUY_TIME = datetime(2026, 6, 1, 1, 0, 0, tzinfo=timezone.utc)  # 10:00 KST
BEFORE_CUTOFF = datetime(2026, 6, 1, 4, 30, 0, tzinfo=timezone.utc)  # 13:30 KST
AFTER_CUTOFF = datetime(2026, 6, 1, 5, 1, 0, tzinfo=timezone.utc)  # 14:01 KST


def _manager(tpl: dict | None = {"is_enabled": True, "hour": 14, "minute": 0, "min_pnl_pct": 0.0}):
    config = {
        "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022},
        "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
        "partial_take_profit": {"is_enabled": True, "levels": [{"pct": 0.025, "sell_ratio": 0.4}]},
        "trailing_stop": {"is_enabled": True, "activation_pct": 0.025, "drop_pct": 0.015},
        "fast_fail": {"is_enabled": False},
    }
    if tpl is not None:
        config["time_profit_lock"] = tpl
    return DayTradingExitManager(config=config)


def _setup(mgr, code="000001"):
    mgr.record_entry(code, 10000)
    mgr._entry_times[code] = BUY_TIME
    return code


def test_fires_when_profitable_after_cutoff():
    """14:00 이후 수익(+1%) → time_profit_lock 전량 청산."""
    mgr = _manager()
    code = _setup(mgr)
    sig = mgr.check_exit(code, 10100, 10000, intraday_vwap=0, now=AFTER_CUTOFF)
    assert sig is not None and sig.reason == "time_profit_lock"
    assert sig.sell_ratio == 1.0


def test_not_fired_before_cutoff():
    """컷오프(14:00) 이전 13:30엔 수익이어도 미발동."""
    mgr = _manager()
    code = _setup(mgr)
    sig = mgr.check_exit(code, 10100, 10000, intraday_vwap=0, now=BEFORE_CUTOFF)
    assert sig is None


def test_not_fired_when_not_profitable():
    """14:00 이후라도 손실(-0.1%)이면 미발동(min_pnl_pct=0 가드)."""
    mgr = _manager()
    code = _setup(mgr)
    sig = mgr.check_exit(code, 9990, 10000, intraday_vwap=0, now=AFTER_CUTOFF)
    assert sig is None


def test_respects_min_pnl_pct():
    """min_pnl_pct=0.5% — +0.3%는 미발동, +0.8%는 발동."""
    mgr = _manager({"is_enabled": True, "hour": 14, "minute": 0, "min_pnl_pct": 0.005})
    code = _setup(mgr)
    assert mgr.check_exit(code, 10030, 10000, intraday_vwap=0, now=AFTER_CUTOFF) is None
    sig = mgr.check_exit(code, 10080, 10000, intraday_vwap=0, now=AFTER_CUTOFF)
    assert sig is not None and sig.reason == "time_profit_lock"


def test_preempts_partial_after_cutoff():
    """14:00 이후 +2.5%(분할 임계)는 분할이 아니라 전량 time_profit_lock."""
    mgr = _manager()
    code = _setup(mgr)
    sig = mgr.check_exit(code, 10250, 10000, intraday_vwap=0, now=AFTER_CUTOFF)
    assert sig is not None and sig.reason == "time_profit_lock"
    assert sig.sell_ratio == 1.0


def test_full_tp_precedence_over_time_lock():
    """+4.5% 전량익절은 time_profit_lock보다 우선(가드: pnl < tp2)."""
    mgr = _manager()
    code = _setup(mgr)
    sig = mgr.check_exit(code, 10450, 10000, intraday_vwap=0, now=AFTER_CUTOFF)
    assert sig is not None and sig.reason == "full_tp"


def test_stop_loss_precedence_over_time_lock():
    """14:00 이후라도 손절선(-2.2%) 이탈이면 손절 우선."""
    mgr = _manager()
    code = _setup(mgr)
    sig = mgr.check_exit(code, 9770, 10000, intraday_vwap=0, now=AFTER_CUTOFF)
    assert sig is not None and sig.reason == "stop_loss"


def test_disabled_by_config():
    """time_profit_lock 미설정이면 14:00 이후 수익이어도 미발동."""
    mgr = _manager(tpl=None)
    code = _setup(mgr)
    sig = mgr.check_exit(code, 10100, 10000, intraday_vwap=0, now=AFTER_CUTOFF)
    assert sig is None
