"""엔진이 유니버스 스냅샷을 어떻게 적재하는가 (Stage 0 계측).

계측의 가치는 전수성과 정규화에 있다. 두 가지가 깨지면 데이터가 못 쓰게 된다:
  ① 스캔마다 같은 종목을 다시 남기면 5분 주기가 표본을 수십 배 부풀려 게이트
     중요도를 왜곡한다(2026-07-30 틱 200배 부풀림 교훈) → 종목-일 1회.
  ② 파이프라인 phase 로 새면 UI 후보 목록과 파이프라인 집계를 덮는다 → pipeline_id
     없이 계측 전용 phase 로만 적재.
"""

from datetime import datetime
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.common.market.timezone import KST
from app.worker.trading.strategy.daytrading.engine import DayTradingEngine
from app.worker.trading.strategy.daytrading.universe_snapshot import (
    SNAPSHOT_PHASE,
    UniverseObservation,
)

NOW = datetime(2026, 7, 31, 9, 30, tzinfo=KST)


def _obs(code: str, gate: str = "passed") -> UniverseObservation:
    return UniverseObservation(
        stock_code=code,
        stock_name=f"종목{code}",
        current_price=9_850,
        change_rate=0.04,
        universe="change_rank",
        universe_rank=1,
        gate=gate,
    )


def _engine() -> DayTradingEngine:
    eng = DayTradingEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config={"strategy_type": "daytrading"},
        order_gateway=MagicMock(),
    )
    eng._db.commit = AsyncMock()
    # 공시 조회는 별도 관심사 — 여기서는 없음으로 고정한다.
    eng._recent_disclosures = AsyncMock(return_value={})
    return eng


@pytest.mark.asyncio
async def test_records_every_observation_regardless_of_gate(monkeypatch):
    eng = _engine()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    await eng._record_universe_snapshot(
        "log-1",
        [_obs("000001"), _obs("000002", gate="change_rate"), _obs("000003", gate="already_held")],
        NOW,
    )

    assert [r["stock_code"] for r in recorded] == ["000001", "000002", "000003"]
    assert {r["phase"] for r in recorded} == {SNAPSHOT_PHASE}


@pytest.mark.asyncio
async def test_same_stock_recorded_once_per_day(monkeypatch):
    """5분 주기 스캔이 같은 종목을 반복 남기면 표본이 부풀려진다."""
    eng = _engine()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    await eng._record_universe_snapshot("log-1", [_obs("000001")], NOW)
    await eng._record_universe_snapshot("log-2", [_obs("000001"), _obs("000002")], NOW)

    assert [r["stock_code"] for r in recorded] == ["000001", "000002"]


@pytest.mark.asyncio
async def test_daily_reset_reopens_snapshot(monkeypatch):
    eng = _engine()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    await eng._record_universe_snapshot("log-1", [_obs("000001")], NOW)
    eng._maybe_reset_daily(datetime(2026, 8, 3, 9, 0, tzinfo=KST))
    await eng._record_universe_snapshot("log-2", [_obs("000001")], NOW)

    assert len(recorded) == 2


@pytest.mark.asyncio
async def test_snapshot_stays_out_of_the_trading_pipeline(monkeypatch):
    """pipeline_id 가 붙으면 UI 후보 목록·파이프라인 집계에 계측이 섞인다."""
    eng = _engine()
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    await eng._record_universe_snapshot("log-1", [_obs("000001")], NOW)

    assert recorded[0].get("pipeline_id") is None
    assert recorded[0].get("score") is None


@pytest.mark.asyncio
async def test_context_carries_market_state_without_extra_api_call(monkeypatch):
    """KOSPI 등락률은 레짐 감지가 이미 조회한 값을 재사용한다(추가 호출 0)."""
    eng = _engine()
    eng._regime._last_index_change_rate = -0.0123
    recorded = []

    async def _capture(db, **kw):
        recorded.append(kw)

    monkeypatch.setattr("app.worker.trading.strategy.daytrading.engine.record_scan_detail", _capture)

    await eng._record_universe_snapshot("log-1", [_obs("000001")], NOW)

    ctx = recorded[0]["context"]
    assert ctx["kospi_change_rate"] == pytest.approx(-0.0123)
    assert ctx["snapshot_min"] == 30
    assert ctx["gate"] == "passed"
