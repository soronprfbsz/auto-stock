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
