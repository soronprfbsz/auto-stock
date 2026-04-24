"""데이트레이딩 order_filter 상한가 근접 차단 테스트.

한국 ±30% 제한. 당일매매 전략은 상한가 근접 종목 매수 시 추가 상승
여력이 사라져 기대값 음수. ORB 돌파 같은 후속 필터에서도 prev_close
대비 change_pct 를 따져 25% 이상이면 차단한다.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.strategy.daytrading.order_filter import DayTradingOrderFilter


def _stub_kis_stock(spread_pct: float = 0.001):
    """DayTradingOrderFilter 내부 asking 조회 용 최소 stub."""
    kis = MagicMock()
    asking = MagicMock()
    asking.ask_prices = [10100]
    asking.bid_prices = [10000]
    kis.get_asking_price = AsyncMock(return_value=asking)
    return kis


@pytest.mark.asyncio
async def test_blocks_when_change_from_prev_close_exceeds_max():
    """current 42300, prev_close 32500 → +30.15% 상한가 근접 → 차단."""
    f = DayTradingOrderFilter({"max_change_pct": 0.25})
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="098460",
        current_price=42300,
        intraday_vwap=40000,
        intraday_high=42300,
        recent_up_candles=3,
        prev_close=32500,
    )

    assert ok is False
    assert "near_upper_limit" in reason


@pytest.mark.asyncio
async def test_allows_when_change_within_max():
    """current 39000, prev_close 32500 → +20% → 이 게이트는 통과."""
    f = DayTradingOrderFilter({"max_change_pct": 0.25})
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="098460",
        current_price=39000,
        intraday_vwap=38000,
        intraday_high=39100,
        recent_up_candles=3,
        prev_close=32500,
    )

    # near_upper_limit 사유로는 차단되지 않아야 한다
    assert "near_upper_limit" not in reason


@pytest.mark.asyncio
async def test_no_block_when_prev_close_unknown():
    """prev_close 미제공(0) 시 상한가 게이트는 건너뛴다 (보수적 허용)."""
    f = DayTradingOrderFilter({"max_change_pct": 0.25})
    kis = _stub_kis_stock()

    ok, reason = await f.check(
        kis,
        stock_code="098460",
        current_price=42300,
        intraday_vwap=40000,
        intraday_high=42300,
        recent_up_candles=3,
        prev_close=0,
    )

    assert "near_upper_limit" not in reason
