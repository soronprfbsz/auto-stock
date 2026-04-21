"""KRX 국내주식 호가단위 계산."""

from __future__ import annotations


def krx_tick_size(price: int | float) -> int:
    """KRX 국내주식 일반 구간 호가단위를 반환.

    가격대별 공식 호가단위 (2023.1.25 개정 기준):
      < 2,000: 1원
      < 5,000: 5원
      < 20,000: 10원
      < 50,000: 50원
      < 200,000: 100원
      < 500,000: 500원
      그 외: 1,000원

    ETF/ELW 등은 별도 호가단위가 적용될 수 있으나 본 함수는 일반주 기준.
    """
    p = int(price) if price else 0
    if p < 2_000:
        return 1
    if p < 5_000:
        return 5
    if p < 20_000:
        return 10
    if p < 50_000:
        return 50
    if p < 200_000:
        return 100
    if p < 500_000:
        return 500
    return 1_000
