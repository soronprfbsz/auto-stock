import importlib.util
import pathlib
import sys

spec = importlib.util.spec_from_file_location(
    "cfd", pathlib.Path(__file__).with_name("counterfactual_daily.py")
)
cfd = importlib.util.module_from_spec(spec)
sys.modules["cfd"] = cfd
spec.loader.exec_module(cfd)


def C(date, o, h, low, c, v):  # DailyCandle 헬퍼
    return cfd.DailyCandle(date=date, open=o, high=h, low=low, close=c, volume=v)


def test_module_loads_and_constants():
    assert cfd.STRATEGIES == ("pullback", "closing_price", "breakout")
    assert cfd.EXIT_DEFAULTS["pullback"]["sl_pct"] == -0.045
    assert cfd._parse_args(["--strategy", "pullback"]).strategy == "pullback"


def _mk_series(n, close=10000, vol=1000):
    # n개 평탄 캔들 (과거→최신)
    return [C(f"2026{i:04d}", close, close, close, close, vol) for i in range(n)]


def test_indicators_basic():
    s = _mk_series(25)
    # 오늘(i=24): 고가 11000, 종가 10500, 거래량 2000, 전일종가 10000
    s[24] = C("20260125", 10200, 11000, 10100, 10500, 2000)
    ind = cfd.compute_indicators(
        s, 24, ma_windows=(5, 20), bb_period=20, high_lookback=20
    )
    assert round(ind["high_change_pct"], 4) == 0.1  # (11000-10000)/10000
    assert round(ind["pullback_pct"], 6) == round((11000 - 10500) / 11000, 6)
    assert round(ind["change_rate"], 4) == 0.05  # (10500-10000)/10000
    assert round(ind["volume_ratio"], 2) == 2.0  # 2000/1000
    assert ind["ma20"] == 10000  # 직전 20봉 종가 평균
    assert ind["trading_value"] == 10500 * 2000
    assert ind["bearish5"] == 0
    assert round(ind["close_vs_high"], 6) == round(10500 / 11000, 6)
    assert ind["bb_lower"] == 10000.0  # flat 시리즈 → std=0 → bb_lower=mid
    assert ind["high_lookback_max"] == 10000


def test_indicators_insufficient_history_returns_none():
    s = _mk_series(10)
    assert (
        cfd.compute_indicators(s, 5, ma_windows=(120,), bb_period=20, high_lookback=20)
        is None
    )


def _entry_series():
    # 직전 20봉 종가 10000(평탄), 거래량 1e7 → 오늘만 조작
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    return s


def test_entry_pullback_pass_and_boundary():
    s = _entry_series()
    cfg = cfd.ENTRY_DEFAULTS["pullback"]
    # 고가 11500(+15%), 종가 10500(눌림 (11500-10500)/11500=8.7% in[5,10]), close>MA5,MA20
    s[20] = C("d20", 10300, 11500, 10200, 10500, 15_000_000)
    ok, snap = cfd.entry_pullback(s, 20, cfg)
    assert ok is True
    # 눌림 과다(고가 대비 -12%) → reject
    s[20] = C(
        "d20", 10300, 12000, 10000, 10560, 10_000_000
    )  # pullback=(12000-10560)/12000=12%
    ok2, _ = cfd.entry_pullback(s, 20, cfg)
    assert ok2 is False


def test_entry_closing_high_change_boundary():
    s = _entry_series()
    cfg = dict(cfd.ENTRY_DEFAULTS["closing_price"], ma_period=20)  # 테스트는 20봉만
    # vol_ratio ≤0.5: 오늘 거래량 = 전일*0.4. high_change 0.119 < 0.12 → reject
    s[20] = C("d20", 10100, int(10000 * 1.119), 10050, 10500, 4_000_000)
    assert cfd.entry_closing(s, 20, cfg)[0] is False
    # high_change 0.13 ≥0.12, close>MA20, vol_ratio 0.4, hc<0.25 → pass
    s[20] = C("d20", 10100, int(10000 * 1.13), 10050, 10500, 4_000_000)
    assert cfd.entry_closing(s, 20, cfg)[0] is True
    # excessive_spike: high_change 0.26 → reject
    s[20] = C("d20", 10100, int(10000 * 1.26), 10050, 10500, 4_000_000)
    assert cfd.entry_closing(s, 20, cfg)[0] is False


def test_entry_pullback_score_gate():
    # 모든 하드게이트 통과하나 score≈27 < 50 → score 게이트로 차단
    s = _entry_series()
    s[20] = C("d20", 10100, 11060, 10050, 10500, 5_700_000)
    assert cfd.entry_pullback(s, 20, cfd.ENTRY_DEFAULTS["pullback"])[0] is False
    # min_score=0 으로 낮추면 통과 → 차단 사유가 score 게이트임을 입증
    low = dict(cfd.ENTRY_DEFAULTS["pullback"], min_score=0.0)
    assert cfd.entry_pullback(s, 20, low)[0] is True


def test_entry_breakout_change_rate_and_breakout_boundary():
    s = _entry_series()
    cfg = dict(cfd.ENTRY_DEFAULTS["breakout"], high_lookback=20)
    # change_rate 0.05, vol_ratio 2.0, today_high 10600≥직전20최고 10000, close/high=10500/10600=0.991≥0.93
    s[20] = C("d20", 10100, 10600, 10050, 10500, 20_000_000)
    assert cfd.entry_breakout(s, 20, cfg)[0] is True
    # change_rate 0.26 ≥0.25 → reject
    s[20] = C("d20", 10100, 13000, 10050, 12600, 20_000_000)
    assert cfd.entry_breakout(s, 20, cfg)[0] is False
    # weak close: close/high 0.90 <0.93 → reject (change_rate 0.05 충족)
    s[20] = C("d20", 10100, 11667, 10050, 10500, 20_000_000)  # 10500/11667≈0.90
    assert cfd.entry_breakout(s, 20, cfg)[0] is False


SL = -0.045
PB = [(0.02, 0.33), (0.04, 0.33), (0.05, 1.0)]


def test_exit_gap_stop():
    nb = C("n", 9500, 9600, 9400, 9550, 1000)  # 시가 -5% ≤ -4.5%
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL, PB)
    assert r == "gap_stop"
    assert round(pnl, 4) == -0.05


def test_exit_gap_tp():
    nb = C("n", 10600, 10700, 10550, 10650, 1000)  # 시가 +6% ≥ 최종 TP 5%
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL, PB)
    assert r == "gap_tp"
    assert round(pnl, 4) == 0.06


def test_exit_conservative_intraday_sl():
    nb = C("n", 10050, 10200, 9500, 10100, 1000)  # 시가 +0.5%(밴드), 저가 -5% ≤ SL
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL, PB)
    assert r == "stop_loss"
    assert round(pnl, 4) == -0.045  # 보수: 고가(+2%) 무시, SL 우선, pnl=sl_pct


def test_exit_conservative_timeout():
    nb = C("n", 10100, 10800, 9900, 10500, 1000)  # 시가 +1%(밴드), 저가 -1%(SL미달)
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL, PB)
    assert r == "timeout"
    assert round(pnl, 4) == 0.01  # 보수: 고가 +8% 무시, 시가 프록시


def test_exit_optimistic_partial_then_timeout():
    # 고가 +4%(2%,4% 단계 도달, 5% 미달), 저가 -1%(SL미달), 시가 +1%
    nb = C("n", 10100, 10400, 9900, 10300, 1000)
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL, PB, optimistic=True)
    assert round(pnl, 5) == round(0.33 * 0.02 + 0.33 * 0.04 + 0.34 * 0.01, 5)
    assert r == "take_profit"


def test_exit_optimistic_full_tp():
    nb = C("n", 10100, 10600, 9900, 10550, 1000)  # 고가 +6% → 최종 5% 도달
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL, PB, optimistic=True)
    assert round(pnl, 5) == round(0.33 * 0.02 + 0.33 * 0.04 + 0.34 * 0.05, 5)
    assert r == "take_profit"


def test_exit_single_level():
    lv = [(0.05, 1.0)]
    nb = C("n", 10100, 10800, 9900, 10500, 1000)  # 보수: 고가 무시 → timeout 시가 +1%
    assert cfd.simulate_overnight_exit(10000, nb, -0.05, lv)[0] == "timeout"
    # optimistic: 고가 +8% → 최종 5% 단일 전량
    r, pnl = cfd.simulate_overnight_exit(10000, nb, -0.05, lv, optimistic=True)
    assert r == "take_profit" and round(pnl, 4) == 0.05


def test_exit_optimistic_partial_then_sl():
    # 고가 +4%(1,2단계 인정), 저가가 SL(-4.5%) 정확히 터치 → 잔여 0.34가 SL로 청산, reason=take_profit
    nb = C("n", 10100, 10400, 9550, 10300, 1000)  # low_pnl=(9550-10000)/10000=-0.045=SL
    r, pnl = cfd.simulate_overnight_exit(10000, nb, SL, PB, optimistic=True)
    assert r == "take_profit"
    assert round(pnl, 5) == round(0.33 * 0.02 + 0.33 * 0.04 + 0.34 * SL, 5)


def test_run_backtest_and_summarize():
    # pullback 진입 1건: 21 flat 봉 + 진입봉(i=21) + 익일 청산봉(i=22)
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    s.append(C("entryd", 10300, 11500, 10200, 10500, 15_000_000))  # i=21 진입(score≥50)
    s.append(C("exitd", 10500, 10800, 10450, 10700, 9_000_000))  # i=22 익일 청산봉
    trades = cfd.run_backtest(
        "pullback",
        {"005930": s},
        cfd.ENTRY_DEFAULTS["pullback"],
        cfd.EXIT_DEFAULTS["pullback"],
        cost=0.0033,
        optimistic=False,
    )
    assert len(trades) == 1
    t = trades[0]
    assert t.entry_price == 10500 and t.exit_reason == "timeout"
    assert round(t.gross_pct, 4) == 0.0  # 보수 timeout = 시가 프록시 (10500→10500)
    assert round(t.net_pct, 4) == round(-0.0033, 4)
    summ = cfd.summarize(trades)
    assert summ["n"] == 1
    assert "timeout" in summ["reasons"]


def test_run_backtest_no_entry():
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(23)]
    trades = cfd.run_backtest(
        "pullback",
        {"x": s},
        cfd.ENTRY_DEFAULTS["pullback"],
        cfd.EXIT_DEFAULTS["pullback"],
        cost=0.0033,
        optimistic=False,
    )
    assert trades == []
    assert cfd.summarize(trades)["n"] == 0


def _sweep_series(high, close, vol):
    # 21 flat(10000) + 진입봉(i=21) + 청산봉(i=22). pullback 진입용.
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    s.append(C("e", close - 200, high, close - 300, close, vol))
    s.append(C("x", close, close + 200, close - 100, close + 100, 9_000_000))
    return s


def test_sweep_entry_high_change_max():
    # A: hc=0.13(score~54), B: hc=0.16(score~64). 둘 다 다른 게이트는 통과.
    cbc = {
        "A": _sweep_series(11300, 10600, 20_000_000),
        "B": _sweep_series(11600, 10880, 20_000_000),
    }
    rows = cfd.sweep_entry(
        "pullback",
        cbc,
        cfd.ENTRY_DEFAULTS["pullback"],
        cfd.EXIT_DEFAULTS["pullback"],
        "high_change_max",
        [0.14, 0.18],
        cost=0.0033,
        optimistic=False,
    )
    by_val = {r["value"]: r for r in rows}
    assert by_val[0.14]["n"] == 1  # A만 (B hc=0.16 > 0.14 탈락)
    assert by_val[0.18]["n"] == 2  # 둘 다


def test_sweep_exit_sl():
    cbc = {"A": _sweep_series(11300, 10600, 20_000_000)}
    rows = cfd.sweep_exit(
        "pullback",
        cbc,
        cfd.ENTRY_DEFAULTS["pullback"],
        cfd.EXIT_DEFAULTS["pullback"],
        "sl_pct",
        [-0.03, -0.06],
        cost=0.0033,
        optimistic=False,
    )
    assert len(rows) == 2
    assert {r["value"] for r in rows} == {-0.03, -0.06}
    assert all("n" in r and "win_pct" in r for r in rows)


def test_gap_distribution():
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    s.append(
        C("e", 10400, 11300, 10300, 10600, 20_000_000)
    )  # 진입 close 10600, hc 0.13
    s.append(
        C("x", 10070, 10800, 9900, 10700, 9_000_000)
    )  # gap=(10070-10600)/10600=-5%
    trades = cfd.run_backtest(
        "pullback",
        {"A": s},
        cfd.ENTRY_DEFAULTS["pullback"],
        cfd.EXIT_DEFAULTS["pullback"],
        0.0033,
        False,
    )
    dist = cfd.gap_distribution(trades)
    assert dist["n"] == 1
    assert dist["gap_down_pct"] == 100.0
    assert dist["buckets"]["<=-5%"] == 1


# ===== 사이징 레이어 (2026-06-16 추가) =====


def test_realized_vol_flat_zero_and_known():
    flat = _mk_series(25)  # 평탄 → 수익률 0 → vol 0
    assert cfd.realized_vol(flat, 24, lookback=20) == 0.0
    assert cfd.realized_vol(flat, 5, lookback=20) == 0.0  # 표본 부족 → 0
    # 종가 +1%/-1% 교대 → 알려진 stdev. closes: 10000, 10100, 9999, ...
    s = list(flat)
    closes = [10000]
    for k in range(1, 25):
        closes.append(int(closes[-1] * (1.01 if k % 2 else 0.99)))
    s = [C(f"v{i:03d}", c, c, c, c, 1000) for i, c in enumerate(closes)]
    v = cfd.realized_vol(s, 24, lookback=20)
    assert 0.005 < v < 0.02  # 약 1% 진폭 수익률의 stdev


def _vt(vol, net, gap):
    return cfd.Trade(
        strategy="x",
        stock_code="c",
        entry_date="d",
        entry_price=1000,
        exit_date="d2",
        exit_reason="timeout",
        gross_pct=net,
        net_pct=net,
        gap_pct=gap,
        vol=vol,
    )


def test_risk_conditioned_table_separates_tail():
    # 저변동 6건 = 작은 손익, 고변동 6건 = 큰 음의 tail
    lows = [_vt(0.01, 0.005, 0.001) for _ in range(6)]
    highs = [_vt(0.08, -0.05, -0.04) for _ in range(6)]
    mids = [_vt(0.04, 0.0, 0.0) for _ in range(6)]
    tbl = cfd.risk_conditioned_table(lows + highs + mids, n_buckets=3)
    assert tbl["n"] == 18
    lo, mid, hi = tbl["buckets"]
    assert lo["label"] == "저변동" and hi["label"] == "고변동"
    assert hi["worst_net"] < lo["worst_net"]  # 고변동 tail 더 깊음
    assert hi["gap_down_pct"] > lo["gap_down_pct"]


def test_risk_conditioned_table_too_few():
    assert (
        cfd.risk_conditioned_table([_vt(0.01, 0.0, 0.0)], n_buckets=3)["buckets"] == []
    )


def test_notionals_equal_and_inverse_vol_same_total():
    trades = [_vt(0.02, 0.0, 0.0), _vt(0.08, 0.0, 0.0), _vt(0.04, 0.0, 0.0)]
    eq = cfd._notionals(trades, "equal")
    inv = cfd._notionals(trades, "inverse_vol")
    assert all(x == cfd.CAPITAL_PER_TRADE for x in eq)
    # 총노출(평균명목) 동일 — 분배만 다름
    assert round(sum(eq)) == round(sum(inv))
    # 저변동(0.02)이 고변동(0.08)보다 큰 명목 배정
    assert inv[0] > inv[1]


def test_sizing_schemes_inverse_vol_cuts_tail():
    # 고변동 종목이 큰 손실 → inverse_vol 이 그 명목을 줄여 worst tail 완화
    trades = [_vt(0.01, 0.01, 0.0) for _ in range(8)] + [_vt(0.10, -0.08, -0.07)]
    rows = cfd.sizing_schemes(trades)
    by = {r["scheme"]: r for r in rows}
    assert (
        by["inverse_vol"]["worst_krw"] > by["equal"]["worst_krw"]
    )  # 덜 음수=tail 완화


def test_max_realized_vol_gate_filters_high_vol():
    # 직전 20봉 평탄(10000) + 진입봉 종가 10500 → 진입 직전 실현변동성 ≈1.1%(막판 +5% 1회).
    s = [C(f"x{i:03d}", 10000, 10000, 10000, 10000, 10_000_000) for i in range(21)]
    s.append(C("entryd", 10300, 11500, 10200, 10500, 15_000_000))  # i=21 진입
    s.append(C("exitd", 10500, 10800, 10450, 10700, 9_000_000))  # 익일 청산
    base = cfd.ENTRY_DEFAULTS["pullback"]
    ex = cfd.EXIT_DEFAULTS["pullback"]
    assert abs(cfd.realized_vol(s, 21) - 0.011) < 0.003  # vol ≈1.1%
    # 게이트 off → 진입 1건
    assert len(cfd.run_backtest("pullback", {"A": s}, base, ex, 0.0033, False)) == 1
    # 상한 0.005 < 1.1% → 차단
    gated = dict(base, max_realized_vol=0.005)
    assert len(cfd.run_backtest("pullback", {"A": s}, gated, ex, 0.0033, False)) == 0
    # 상한 0.05 > 1.1% → 통과
    loose = dict(base, max_realized_vol=0.05)
    assert len(cfd.run_backtest("pullback", {"A": s}, loose, ex, 0.0033, False)) == 1
