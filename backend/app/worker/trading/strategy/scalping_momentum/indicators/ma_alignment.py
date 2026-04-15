"""이동평균 정배열 (MA5 > MA20 > MA60) 판정."""

from __future__ import annotations

from collections.abc import Sequence


def sma(values: Sequence[float], period: int) -> float | None:
    """최근 period 개 값의 단순 평균. 데이터 부족 시 None."""
    if period <= 0 or len(values) < period:
        return None
    window = values[-period:]
    return sum(window) / period


def is_ma_aligned(closes: Sequence[float]) -> bool:
    """정배열 (MA5 > MA20 > MA60) 판정.

    EntryRuleEvaluator 5번째 조건. MA60 계산을 위해 최소 60개 5분봉 필요.
    데이터 부족 시 False 반환(진입 거부).
    """
    ma5 = sma(closes, 5)
    ma20 = sma(closes, 20)
    ma60 = sma(closes, 60)
    if ma5 is None or ma20 is None or ma60 is None:
        return False
    return ma5 > ma20 > ma60
