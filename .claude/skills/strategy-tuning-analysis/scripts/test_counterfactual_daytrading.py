import importlib.util
import pathlib
from datetime import datetime, time as dtime, timedelta, timezone

spec = importlib.util.spec_from_file_location(
    "cfd", pathlib.Path(__file__).with_name("counterfactual_daytrading.py")
)
cf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cf)

UTC = timezone.utc


def _utc_for_kst(h, m):
    """KST h:m 시각의 UTC datetime (코드가 +9h 해서 KST로 환산)."""
    return datetime(2026, 6, 1, h, m, tzinfo=UTC) - timedelta(hours=9)


def test_stop_loss():
    entry = _utc_for_kst(10, 0)
    ticks = [(_utc_for_kst(10, 1), 9900), (_utc_for_kst(10, 2), 9780)]  # -2.2%
    net, why = cf.sim_policy(
        ticks, entry, 10000, 9800, {"kind": "trail", "act": 0.025, "drop": 0.015}
    )
    assert why == "stop"
    assert round(net, 4) == -0.022


def test_full_tp():
    entry = _utc_for_kst(10, 0)
    ticks = [(_utc_for_kst(10, 1), 10200), (_utc_for_kst(10, 2), 10450)]  # +4.5%
    net, why = cf.sim_policy(
        ticks, entry, 10000, 10100, {"kind": "trail", "act": 0.025, "drop": 0.015}
    )
    assert why == "full_tp"
    assert round(net, 4) == 0.045


def test_trailing():
    # peak +3%(activation 2.5% 도달) 후 1.6% 되밀려 +1.4% → trailing(drop 1.5% 초과).
    entry = _utc_for_kst(10, 0)
    ticks = [(_utc_for_kst(10, 1), 10300), (_utc_for_kst(10, 2), 10140)]
    net, why = cf.sim_policy(
        ticks, entry, 10000, 10050, {"kind": "trail", "act": 0.025, "drop": 0.015}
    )
    assert why == "trail"
    assert round(net, 4) == 0.014


def test_time_lock_applies_before_cutoff():
    # 13:00 진입(컷오프 14:00 이전) → 14:01 수익권 틱에서 time 청산.
    entry = _utc_for_kst(13, 0)
    ticks = [(_utc_for_kst(13, 30), 10050), (_utc_for_kst(14, 1), 10100)]
    pol = {"kind": "time", "at": dtime(14, 0), "min_profit": 0.0}
    net, why = cf.sim_policy(ticks, entry, 10000, 9950, pol)
    assert why == "time"
    assert round(net, 4) == 0.01


def test_time_lock_skips_post_cutoff_entry():
    # 14:30 진입(컷오프 14:00 이후) → time 정책 무손상, 실제청산가 유지.
    entry = _utc_for_kst(14, 30)
    ticks = [(_utc_for_kst(14, 31), 10100), (_utc_for_kst(14, 40), 10080)]
    pol = {"kind": "time", "at": dtime(14, 0), "min_profit": 0.0}
    net, why = cf.sim_policy(ticks, entry, 10000, 9950, pol)
    assert why == "actual"
    assert round(net, 4) == -0.005  # (9950-10000)/10000


def test_no_trigger_returns_actual():
    entry = _utc_for_kst(10, 0)
    ticks = [(_utc_for_kst(10, 1), 10010), (_utc_for_kst(10, 2), 10020)]
    net, why = cf.sim_policy(
        ticks, entry, 10000, 10030, {"kind": "trail", "act": 0.025, "drop": 0.015}
    )
    assert why == "actual"
    assert round(net, 4) == 0.003
