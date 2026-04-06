from app.external.kis.constants import (
    MOCK_RATE_LIMIT_PER_SEC,
    REAL_RATE_LIMIT_PER_SEC,
    get_rate_limit_per_sec,
)


def test_real_mode_uses_full_rest_rate_limit():
    assert get_rate_limit_per_sec(True) == REAL_RATE_LIMIT_PER_SEC == 20


def test_mock_mode_uses_lower_rest_rate_limit():
    assert get_rate_limit_per_sec(False) == MOCK_RATE_LIMIT_PER_SEC == 4
