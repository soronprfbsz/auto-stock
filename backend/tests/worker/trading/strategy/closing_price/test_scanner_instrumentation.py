"""ClosingPriceScanner._evaluate — 진입 계측(realized_vol·ma_gap_pct·bb_proximity) 검증.

2026-06-18 분석: closing_price candidate context 에 진입직전 실현변동성·MA20 이격도가
미저장이라 "거래대금이 변동성/이격의 대리변수인지" 분리 불가했다(instrumentation gap).
_evaluate 가 후보 생성 시 세 지표를 채우게 한다(게이트는 추가하지 않음 — 관측 전용).
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.strategy.closing_price.scanner import ClosingPriceScanner


def _dp(close: int, volume: int) -> MagicMock:
    m = MagicMock()
    m.close_price = close
    m.volume = volume
    return m


def _make_kis_pass() -> MagicMock:
    """종가베팅 전 게이트를 통과하는 005930 시나리오.

    prev_close=10000, closes(20d) 변동 → realized_vol>0,
    ma20≈9135.5 < current 10500 → ma_gap_pct≈+0.149, current>ma=bb_mid → bb_proximity=0.
    """
    daily = [_dp(10500, 500)]  # index0 = 당일(미사용)
    daily.append(_dp(10000, 1000))  # index1 = 전일(prev_close/prev_volume)
    for i in range(19):  # index2..20 → daily_prices[1:21] = 20개 closes
        daily.append(_dp(9000 + i * 10, 1000))
    kis = MagicMock()
    kis.get_daily_price = AsyncMock(return_value=daily)
    price = MagicMock()
    price.current_price = 10500
    price.high_price = 11500  # high_change=(11500-10000)/10000=0.15 ∈[0.12,0.25)
    price.volume = 500  # volume_ratio=500/1000=0.5 ≤1.0
    price.trading_value = 40_000_000_000  # ≥300억
    kis.get_price = AsyncMock(return_value=price)
    return kis


@pytest.mark.asyncio
async def test_evaluate_populates_instrumentation_fields():
    scanner = ClosingPriceScanner()
    kis = _make_kis_pass()

    candidate, rejected = await scanner._evaluate(kis, "005930", "삼성전자")

    assert rejected is None
    assert candidate is not None
    # realized_vol: closes 변동(9000~9180→current 10500) → 양수
    assert candidate.realized_vol > 0
    # ma_gap_pct = current/ma20 - 1 (ma20=9135.5)
    assert candidate.ma_gap_pct == pytest.approx(10500 / 9135.5 - 1, abs=1e-3)
    # bb_proximity: current>ma20(=bb_middle) 게이트 통과 후엔 구조상 항상 0
    # (ma_period==bb_period==20 → bb_middle==ma20). bb 점수 무력을 데이터로 확정.
    assert candidate.bb_proximity == 0.0
