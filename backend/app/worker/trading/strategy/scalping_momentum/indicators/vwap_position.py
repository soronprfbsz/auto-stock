"""VWAP 계산 및 위치 판정 — 5분봉 (price × volume) 누적."""

from __future__ import annotations

from collections.abc import Sequence


def rolling_vwap(prices: Sequence[float], volumes: Sequence[int]) -> float | None:
    """주어진 봉들에 대해 누적 VWAP 계산.

    당일 세션 누적 버전은 엔진에서 장중 누적 pv/vol 을 유지하고 이 함수는
    상대적으로 독립된 순수 계산만 제공한다.
    """
    if len(prices) != len(volumes) or not prices:
        return None
    total_pv = 0.0
    total_vol = 0
    for p, v in zip(prices, volumes, strict=True):
        total_pv += p * v
        total_vol += v
    if total_vol <= 0:
        return None
    return total_pv / total_vol


def is_above_vwap(current_price: float, vwap: float | None) -> bool:
    """현재가가 VWAP 위에 있는지. vwap 이 None 이면 False (진입 거부)."""
    if vwap is None or vwap <= 0:
        return False
    return current_price > vwap
