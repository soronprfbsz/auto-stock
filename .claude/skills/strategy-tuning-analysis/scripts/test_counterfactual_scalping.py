import importlib.util, pathlib

spec = importlib.util.spec_from_file_location(
    "cf", pathlib.Path(__file__).with_name("counterfactual_scalping.py")
)
cf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cf)


def test_stop_loss_hit_at_60s():
    # range_bottom_entry sl=-0.9%. +60s에 -1.0% → sl 청산 -0.009.
    r = cf.simulate_exit_pnl(
        "range_bottom_entry", 10000, {60: 9900, 120: 9950, 180: 10100}
    )
    assert r["exit_reason"] == "stop_loss"
    assert round(r["pnl_pct"], 4) == -0.009


def test_take_profit_hit():
    # tp=+1.8%. +120s에 +2.0% → tp 청산 +0.018.
    r = cf.simulate_exit_pnl(
        "range_bottom_entry", 10000, {60: 10050, 120: 10200, 180: 10100}
    )
    assert r["exit_reason"] == "take_profit"
    assert round(r["pnl_pct"], 4) == 0.018


def test_be_plus_exit():
    # be_plus: 90s 경과(=120s) + ≥+0.8%. +120s에 +1.0% (tp 미달) → be_plus 청산 = 실제수익률.
    r = cf.simulate_exit_pnl(
        "range_bottom_entry", 10000, {60: 10030, 120: 10100, 180: 10050}
    )
    assert r["exit_reason"] == "be_plus"
    assert round(r["pnl_pct"], 4) == 0.010


def test_timeout_flat():
    # 어디에도 안 걸리고 마지막 포인트(180s)에서 timeout 청산.
    r = cf.simulate_exit_pnl(
        "range_bottom_entry", 10000, {60: 10010, 120: 10020, 180: 10030}
    )
    assert r["exit_reason"] == "timeout"
    assert round(r["pnl_pct"], 4) == 0.003


def test_in_loop_timeout_gate():
    # strength_surge timeout=180. 180s에 +0.5% (be_plus 미달 <0.8%, tp/sl 미달)
    # → 루프 내 sec>=timeout_sec 게이트로 timeout 청산 (fallback 아님).
    r = cf.simulate_exit_pnl(
        "strength_surge", 10000, {60: 10050, 120: 10050, 180: 10050}
    )
    assert r["exit_reason"] == "timeout"
    assert r["exit_sec"] == 180
    assert round(r["pnl_pct"], 4) == 0.005


def test_sweep_threshold_tighten():
    # signals: (feature_value, pnl_pct)
    signals = [
        {"feat": 1.1, "pnl_pct": -0.009},
        {"feat": 1.4, "pnl_pct": 0.018},
        {"feat": 1.6, "pnl_pct": 0.012},
        {"feat": 2.0, "pnl_pct": -0.006},
    ]
    rows = cf.sweep_threshold(signals, feature="feat", candidates=[1.0, 1.3, 1.5])
    # threshold 1.5: feat>=1.5 → [1.6:+0.012, 2.0:-0.006] = 2건, 합 +0.006, 승률 50%
    r15 = next(r for r in rows if r["threshold"] == 1.5)
    assert r15["kept"] == 2
    assert round(r15["pnl_sum"], 4) == 0.006
    assert round(r15["win_rate"], 2) == 0.5


def test_infer_primary_signal():
    # range_position<=0.4 → range_bottom_entry (두 조건 동시 충족 시 range_position 우선)
    assert (
        cf.infer_primary_signal({"range_position": 0.25, "imbalance_ratio": 2.0})
        == "range_bottom_entry"
    )
    # range_position 없고 imbalance_ratio>=1.3 → orderbook_imbalance
    assert cf.infer_primary_signal({"imbalance_ratio": 1.5}) == "orderbook_imbalance"
    # range_position>0.4 + imbalance_ratio>=1.3 → orderbook_imbalance
    assert (
        cf.infer_primary_signal({"range_position": 0.6, "imbalance_ratio": 1.8})
        == "orderbook_imbalance"
    )
    # 조건 미충족 → default
    assert (
        cf.infer_primary_signal({"range_position": 0.7, "imbalance_ratio": 1.1})
        == "default"
    )
    # 피처 없음 → default
    assert cf.infer_primary_signal({}) == "default"
