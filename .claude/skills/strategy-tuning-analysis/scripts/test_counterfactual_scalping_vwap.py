import importlib.util
import pathlib

spec = importlib.util.spec_from_file_location(
    "cfsv", pathlib.Path(__file__).with_name("counterfactual_scalping_vwap.py")
)
cf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cf)


def test_stop_loss():
    # 진입 10000, 120s에 -2.0% → SL 청산 -0.02 (라이브 sl_pct).
    r = cf.simulate_exit(10000, [(60, 9900), (120, 9800)])
    assert r["exit_reason"] == "stop_loss"
    assert round(r["pnl_pct"], 4) == -0.02
    assert r["exit_sec"] == 120


def test_trailing_after_activation():
    # peak +1.6%(activation 1.5% 도달) 후 1.1% 되밀려 +0.5% → trailing 청산(drop 1.0% 초과).
    r = cf.simulate_exit(10000, [(60, 10160), (120, 10050)])
    assert r["exit_reason"] == "trailing_stop"
    assert round(r["pnl_pct"], 4) == 0.005
    assert r["exit_sec"] == 120


def test_trailing_not_armed_below_activation():
    # peak +1.0%(activation 1.5% 미달) → 1.1% 되밀려도 trailing 미발동, timeout.
    r = cf.simulate_exit(10000, [(60, 10100), (120, 9990)])
    assert r["exit_reason"] == "timeout"
    assert round(r["pnl_pct"], 4) == -0.001


def test_timeout_at_300s():
    # SL/trailing 미발동, 300s 도달 → timeout 청산(마지막 pnl).
    r = cf.simulate_exit(10000, [(60, 10010), (300, 10030)])
    assert r["exit_reason"] == "timeout"
    assert r["exit_sec"] == 300
    assert round(r["pnl_pct"], 4) == 0.003


def test_no_ticks():
    r = cf.simulate_exit(10000, [])
    assert r["exit_reason"] == "no_ticks"


def test_sweep_le_loosen():
    # range_position 같은 '낮을수록 좋은' 피처: threshold<= 필터.
    signals = [
        {"range_position": 0.10, "pnl_pct": 0.012},
        {"range_position": 0.25, "pnl_pct": -0.02},
        {"range_position": 0.40, "pnl_pct": 0.005},
        {"range_position": 0.60, "pnl_pct": -0.02},
    ]
    rows = cf._sweep_le(signals, "range_position", [0.10, 0.25, 0.40])
    # threshold 0.25: range_position<=0.25 → [0.10:+0.012, 0.25:-0.02] = 2건, 합 -0.008
    th, n, wr, ps = next(r for r in rows if r[0] == 0.25)
    assert n == 2
    assert round(ps, 4) == -0.008
    assert round(wr, 1) == 50.0
