"""AI 판단과 그 결과 phase 를 연결하는 `scan_detail.ai_decision_id` (2026-07-31).

컬럼은 처음부터 있었지만 **전 전략 통틀어 한 번도 채워진 적이 없다**(2026-05-13 이후
scan_detail 41만행 중 0건). 그래서 "AI 의 hold 판단이 실제로 나쁜 셋업을 골랐는가"를
검증하려면 종목·시각 ±90초 근접 조인에 의존해야 했고, 그 조인은 같은 순간의 다른
phase 행(risk_block 등)을 잡아 기준가가 어긋날 수 있다.

이 판정은 지금 진행 중이다 — daytrading AI 는 프롬프트가 buy/hold 어휘만 가르치는데
엔진 차단 조건은 `decision=="sell"` 이라 실측 차단률이 0%다. 어휘를 고칠지 말지는
hold 의 변별력 실측에 달려 있으므로, 그 실측이 정확해야 한다.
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
    "max_holdings": 3,
    "ai": {"role": "block_only"},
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


def _engine_with_signal() -> DayTradingEngine:
    """ORB 신호가 나 AI 평가까지 도달하는 엔진."""
    eng = DayTradingEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config=CFG,
        order_gateway=MagicMock(),
    )
    eng._db.commit = AsyncMock()
    eng._scan_log_id = "log-1"
    eng._pipeline_ids[STOCK] = "pipe-1"
    eng._portfolio = MagicMock()
    eng._portfolio.get_holdings = AsyncMock(return_value=[])
    eng._portfolio.get_total_asset = AsyncMock(return_value=10_000_000)

    candles = [_candle(i, 4300 + i * 10) for i in range(10)]
    agg = CandleAggregator(max_candles=200)
    agg.preload(candles)
    eng._candles[STOCK] = agg
    eng._orb.try_set_range(STOCK, candles)

    orb_signal = MagicMock()
    orb_signal.or_high = 4400
    orb_signal.or_low = 4300
    eng._orb.check_breakout_with_reason = MagicMock(return_value=(orb_signal, ""))
    eng._vwap_pullback.check_with_reason = MagicMock(return_value=(None, "stub"))
    # 품질 필터는 이 테스트의 관심사가 아니다 — 차단해서 quality_block 을 관측한다.
    eng._order_filter.check = AsyncMock(return_value=(False, "직전 5분 모멘텀 부족"))
    eng._kis_stock = MagicMock()
    eng._kis_stock.get_price = AsyncMock(side_effect=Exception("stub"))
    return eng


@pytest.mark.asyncio
async def test_quality_block_carries_ai_decision_id(monkeypatch):
    eng = _engine_with_signal()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    ai_result = MagicMock()
    ai_result.decision = "hold"
    ai_result.confidence = 0.8
    ai_result.reasoning = "관망"
    eng._ai_advisor = MagicMock()
    eng._ai_advisor.safe_advise = AsyncMock(return_value=ai_result)

    saved = MagicMock()
    saved.id = "ai-uuid-1"

    async def _save(db, **kw):
        return saved

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)
    monkeypatch.setattr("app.common.logging.ai_decision_logger.save_ai_decision", _save)

    await eng._process_tick(
        {"stock_code": STOCK, "current_price": 4500, "accumulated_volume": 500_000},
        datetime(2026, 7, 31, 10, 0, tzinfo=KST),
    )

    blocks = [r for r in recorded if r["phase"] == "quality_block"]
    assert blocks, "품질 차단이 기록돼야 한다"
    assert blocks[0]["ai_decision_id"] == "ai-uuid-1"


@pytest.mark.asyncio
async def test_ai_failure_leaves_link_empty_without_breaking_entry(monkeypatch):
    """AI 호출이 실패해도 진입 평가는 계속된다 — 링크만 비워둔다."""
    eng = _engine_with_signal()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    eng._ai_advisor = MagicMock()
    eng._ai_advisor.safe_advise = AsyncMock(side_effect=Exception("provider down"))

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    await eng._process_tick(
        {"stock_code": STOCK, "current_price": 4500, "accumulated_volume": 500_000},
        datetime(2026, 7, 31, 10, 0, tzinfo=KST),
    )

    blocks = [r for r in recorded if r["phase"] == "quality_block"]
    assert blocks, "AI 실패가 진입 평가를 막으면 안 된다"
    assert blocks[0]["ai_decision_id"] is None
