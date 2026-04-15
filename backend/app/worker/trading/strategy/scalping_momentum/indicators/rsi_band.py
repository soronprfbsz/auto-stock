"""RSI (Wilder) 계산 — 5분봉 종가 기반."""

from __future__ import annotations

from collections.abc import Sequence


def compute_rsi(closes: Sequence[float], period: int = 14) -> float | None:
    """Wilder RSI 계산. 데이터 부족 시 None.

    Args:
        closes: 시간 오름차순 종가 리스트 (가장 최근이 마지막).
        period: RSI 기간 (기본 14).
    """
    if len(closes) < period + 1:
        return None

    gains: list[float] = []
    losses: list[float] = []
    for i in range(1, period + 1):
        diff = closes[i] - closes[i - 1]
        if diff >= 0:
            gains.append(diff)
            losses.append(0.0)
        else:
            gains.append(0.0)
            losses.append(-diff)

    avg_gain = sum(gains) / period
    avg_loss = sum(losses) / period

    for i in range(period + 1, len(closes)):
        diff = closes[i] - closes[i - 1]
        gain = diff if diff >= 0 else 0.0
        loss = -diff if diff < 0 else 0.0
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period

    if avg_loss == 0:
        return 100.0
    rs = avg_gain / avg_loss
    return 100.0 - (100.0 / (1.0 + rs))
