"""데이트레이딩 진입 캔들 정렬 회귀 테스트 (2026-07-28 진단).

2026-06-01(3d1dc84)에 `recent_candle_close=candles[-1].close` 가 들어갔으나 엔진이
쓰는 `CandleAggregator.get_candles()` 는 **최신이 인덱스 0** 이라, `candles[-1]` 이
장 시작 무렵 봉이 됐다. 그 결과 상승 종목일수록 ref 가 VWAP 보다 크게 낮아
"VWAP 위 미달" 로 전량 오차단 — 07-09 이후 매수 0건, quality_block 사유의 82%.

실측 사례(2026-07-28 333430): 현재가 4,445 / VWAP 4,309(+3.1%) 인데 필터가 받은
ref 는 3,765(-15%) 였다. 진입 판정에 쓰는 캔들이 과거→최신 오름차순이어야 함을
못박는다.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle, CandleAggregator
from app.worker.trading.strategy.daytrading.orb_detector import OrbDetector
from app.worker.trading.strategy.daytrading.order_filter import DayTradingOrderFilter


def _candle(minute: int, close: float, high: float | None = None, low: float | None = None) -> Candle:
    ts = datetime(2026, 7, 28, 9, 0, tzinfo=KST) + timedelta(minutes=minute)
    return Candle(
        timestamp=ts,
        open=close,
        high=high if high is not None else close,
        low=low if low is not None else close,
        close=close,
        volume=100,
    )


def _rising_session() -> CandleAggregator:
    """장초반 3,765 → 현재 4,445 로 오른 하루 (333430 재현)."""
    closes = [3765, 3800, 3900, 4000, 4100, 4200, 4300, 4380, 4420, 4445]
    agg = CandleAggregator(max_candles=200)
    agg.preload([_candle(i, c) for i, c in enumerate(closes)])
    return agg


def _stub_kis_stock():
    kis = MagicMock()
    asking = MagicMock()
    asking.ask_prices = [4450]
    asking.bid_prices = [4445]
    kis.get_asking_price = AsyncMock(return_value=asking)
    return kis


@pytest.mark.asyncio
async def test_vwap_gate_passes_with_chronological_candles():
    """진입 판정 캔들이 오름차순이면 ref=최신 봉 종가 → VWAP 위 통과."""
    candles = _rising_session().get_candles_oldest_first()
    f = DayTradingOrderFilter({"require_above_vwap": True, "max_intraday_pullback_pct": 0.08})

    ok, reason = await f.check(
        _stub_kis_stock(),
        stock_code="333430",
        current_price=4445,
        intraday_vwap=4309,
        intraday_high=4680,
        recent_up_candles=3,
        recent_candle_close=candles[-1].close,
    )

    assert candles[-1].close == 4445
    assert ok is True, reason


@pytest.mark.asyncio
async def test_vwap_gate_falsely_blocks_when_candles_reversed():
    """정렬이 최신순이면 ref 가 장초반 봉이 돼 오차단 — 07-28 실측 증상."""
    candles = _rising_session().get_candles()  # 최신이 인덱스 0
    f = DayTradingOrderFilter({"require_above_vwap": True, "max_intraday_pullback_pct": 0.08})

    ok, reason = await f.check(
        _stub_kis_stock(),
        stock_code="333430",
        current_price=4445,
        intraday_vwap=4309,
        intraday_high=4680,
        recent_up_candles=3,
        recent_candle_close=candles[-1].close,
    )

    assert candles[-1].close == 3765
    assert ok is False
    assert "VWAP 위 미달" in reason


def test_pre5m_momentum_uses_recent_five_minutes():
    """pre5m = candles[-6].close 는 오름차순에서만 '5분 전'을 가리킨다."""
    candles = _rising_session().get_candles_oldest_first()
    pre5m = (4445 - candles[-6].close) / candles[-6].close
    assert candles[-6].close == 4100
    assert pre5m == pytest.approx(0.0841, abs=1e-4)


def test_opening_range_uses_first_candles_of_session():
    """OR = 개장 첫 N봉. 오름차순 전체를 넘겨도 최근 봉이 섞이면 안 된다."""
    candles = _rising_session().get_candles_oldest_first()
    orb = OrbDetector(orb_candle_count=3, orb_volume_ratio=1.5)

    assert orb.try_set_range("333430", candles) is True
    or_high, or_low, _ = orb.get_range("333430")

    assert or_high == 3900  # 첫 3봉(3765·3800·3900)
    assert or_low == 3765
