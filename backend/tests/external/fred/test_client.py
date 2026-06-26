"""FRED observations 파서 단위 테스트 (순수 함수)."""

from app.external.fred.client import FredBar, parse_fred_observations


def test_parse_standard_observations():
    payload = {
        "observations": [
            {"date": "2026-06-22", "value": "5500.10"},
            {"date": "2026-06-23", "value": "5510.50"},
        ]
    }
    assert parse_fred_observations(payload) == [
        FredBar("2026-06-22", 5500.10),
        FredBar("2026-06-23", 5510.50),
    ]


def test_parse_skips_missing_value_dot():
    # FRED는 휴장/결측을 value="." 로 준다
    payload = {
        "observations": [
            {"date": "2026-06-22", "value": "."},
            {"date": "2026-06-23", "value": "5510.50"},
            {"date": "2026-06-24", "value": ""},
        ]
    }
    bars = parse_fred_observations(payload)
    assert len(bars) == 1
    assert bars[0].date == "2026-06-23"


def test_parse_empty_or_malformed_returns_empty():
    assert parse_fred_observations({}) == []
    assert parse_fred_observations({"observations": None}) == []
    assert parse_fred_observations({"observations": [{"date": "x", "value": "abc"}]}) == []
