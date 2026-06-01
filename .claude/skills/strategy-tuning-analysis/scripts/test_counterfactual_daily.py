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
    assert cfd.EXIT_DEFAULTS["pullback"]["sl_pct"] == -0.04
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
