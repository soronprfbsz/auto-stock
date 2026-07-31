"""risk_block 이 틱마다 기록되던 문제 (2026-07-31 실측).

07-31 하루 `risk_block` 이 **13,213행** 쌓였는데 실제 종목은 **6개**였다. 전부
"동시 보유 한도 초과"로, 보유가 3/3 이 되는 순간부터 구독 중인 모든 종목의 모든
틱이 기록된 것이다. `entry_rejected` 에는 종목+사유당 30초 쿨다운이 있는데 리스크
분기에만 없었다.

이건 매매에 영향이 없지만 **게이트 중요도 판정을 왜곡한다** — 틱 카운트로 게이트를
비교하면 쿨다운 없는 게이트가 최대 200배 부풀려 보인다(2026-07-30 종목-일 정규화로
확인된 함정). scan_detail 비대도 부수 비용이다.
"""

from datetime import datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle, CandleAggregator
from app.worker.trading.strategy.daytrading.engine import DayTradingEngine

STOCK = "005930"

CFG = {
    "strategy_type": "daytrading",
    "orb_candle_count": 3,
    "max_holdings": 1,
    "trading_windows": {
        "orb_start": "09:00",
        "orb_entry_start": "09:30",
        "orb_end": "10:30",
        "pullback_start": "10:30",
        "pullback_end": "13:00",
    },
}


def _candle(minute: int, close: float) -> Candle:
    ts = datetime(2026, 7, 31, 9, 0, tzinfo=KST) + timedelta(minutes=minute)
    return Candle(timestamp=ts, open=close - 1, high=close, low=close - 2, close=close, volume=100)


def _engine_at_holding_cap() -> DayTradingEngine:
    """보유 한도가 이미 찬 상태 — 모든 틱이 risk_block 분기로 들어간다."""
    eng = DayTradingEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config=CFG,
        order_gateway=MagicMock(),
    )
    eng._db.commit = AsyncMock()
    eng._scan_log_id = "log-1"
    eng._pipeline_ids[STOCK] = "pipe-1"

    other = MagicMock()
    other.stock_code = "000660"
    other.average_buy_price = 100_000
    eng._portfolio = MagicMock()
    eng._portfolio.get_holdings = AsyncMock(return_value=[other])
    eng._portfolio.get_total_asset = AsyncMock(return_value=10_000_000)

    candles = [_candle(i, 4300 + i * 10) for i in range(10)]
    agg = CandleAggregator(max_candles=200)
    agg.preload(candles)
    eng._candles[STOCK] = agg
    return eng


async def _tick(eng: DayTradingEngine, minute: int) -> None:
    await eng._process_tick(
        {"stock_code": STOCK, "current_price": 4630, "accumulated_volume": 500_000},
        datetime(2026, 7, 31, 10, minute, tzinfo=KST),
    )


@pytest.mark.asyncio
async def test_repeated_ticks_record_risk_block_once(monkeypatch):
    """같은 종목·같은 사유가 연속 틱마다 기록되면 안 된다."""
    eng = _engine_at_holding_cap()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    for _ in range(5):
        await _tick(eng, 0)

    blocks = [r for r in recorded if r["phase"] == "risk_block"]
    assert len(blocks) == 1
    assert "동시 보유 한도" in blocks[0]["block_reason"]


@pytest.mark.asyncio
async def test_risk_block_records_again_after_cooldown(monkeypatch):
    """쿨다운이 지나면 다시 기록해야 한다 — 차단이 지속되는 사실 자체는 남아야 한다."""
    eng = _engine_at_holding_cap()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    clock = [1000.0]
    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.time.monotonic", lambda: clock[0])

    await _tick(eng, 0)
    clock[0] += 31.0
    await _tick(eng, 1)

    assert len([r for r in recorded if r["phase"] == "risk_block"]) == 2


@pytest.mark.asyncio
async def test_cooldown_is_per_stock(monkeypatch):
    """다른 종목의 차단까지 삼키면 안 된다."""
    eng = _engine_at_holding_cap()
    eng._pipeline_ids["035720"] = "pipe-2"
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    await _tick(eng, 0)
    await eng._process_tick(
        {"stock_code": "035720", "current_price": 50_000, "accumulated_volume": 100_000},
        datetime(2026, 7, 31, 10, 0, tzinfo=KST),
    )

    blocks = [r for r in recorded if r["phase"] == "risk_block"]
    assert {b["stock_code"] for b in blocks} == {STOCK, "035720"}
