"""세션별 거래량 임계값 판정."""

from __future__ import annotations

from collections.abc import Sequence


def avg_volume_last_n(volumes: Sequence[int], n: int) -> float | None:
    """직전 n개 거래량 평균. 데이터 부족 시 None."""
    if n <= 0 or len(volumes) < n:
        return None
    window = volumes[-n:]
    return sum(window) / n


def volume_meets_session(
    last_volume: int,
    avg_volume: float | None,
    session_multiplier: float | None,
) -> bool:
    """마지막 봉 거래량이 세션 임계값(평균 × 배수) 이상인지 판정.

    세션 설정에 multiplier 가 None 이면 (pre_open, late_close) 항상 False.
    데이터 부족 시에도 False (진입 거부).
    """
    if session_multiplier is None or avg_volume is None or avg_volume <= 0:
        return False
    return last_volume >= avg_volume * session_multiplier
