"""free_issue 분석 계측 — 스테이징·진입이 scan_detail 파이프라인에 남는지 검증.

라이브 회귀 배경(2026-08-03): free_issue 는 candidate 를 pipeline_id·컨텍스트 없이
기록하고 진입 시 phase='entry' 를 아예 기록하지 않아, 분석 화면 퍼널·파이프라인
드릴다운에서 전략이 통째로 비어 보였다.
"""

from __future__ import annotations

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.common.logging.scan_detail_logger import record_scan_detail
from app.common.market.timezone import KST
from app.domains.disclosure.models import Disclosure
from app.domains.scan_detail.models import ScanDetail
from app.domains.scan_log.models import ScanLog
from app.worker.trading.strategy.free_issue.engine import FreeIssueEngine

# 금요일 08:00 KST — 직전 영업일은 7/30(목)
NOW = datetime(2026, 7, 31, 8, 0, tzinfo=KST)

FILING = SimpleNamespace(
    is_listed=True,
    corp_cls="Y",
    stock_code="123456",
    rcept_no="20260730000001",
    corp_name="테스트기업",
    report_nm="무상증자결정",
    rcept_dt="20260730",
)


def _engine(db) -> FreeIssueEngine:
    engine = FreeIssueEngine(db=db, redis_client=MagicMock())
    engine._dart = MagicMock()
    return engine


def _kis_with_bars(close: int, volume: int):
    bars = [SimpleNamespace(close_price=close, volume=volume, date=f"202607{d:02d}") for d in range(1, 21)]
    kis = MagicMock()
    kis.get_daily_price_range = AsyncMock(return_value=bars)
    return kis


@pytest.mark.asyncio
async def test_stage_records_candidate_with_pipeline_and_context(db_session):
    """게이트 통과 후보는 pipeline_id·price_at_event·지표 컨텍스트와 함께 남는다."""
    engine = _engine(db_session)
    engine._dart.search_disclosures = AsyncMock(return_value=[FILING])
    # 종가 10,000 × 거래량 200,000 = 거래대금 20억 ≥ 하한 10억 → 통과
    engine._get_kis_stock = AsyncMock(return_value=_kis_with_bars(10_000, 200_000))

    await engine._poll_and_stage(NOW)

    detail = (await db_session.execute(select(ScanDetail))).scalars().one()
    assert detail.phase == "candidate"
    assert detail.pipeline_id is not None
    assert detail.price_at_event == 10_000
    assert detail.context["avg_trading_value_20d"] == 2_000_000_000
    assert detail.context["rcept_no"] == FILING.rcept_no

    scan_log = (await db_session.execute(select(ScanLog))).scalars().one()
    assert scan_log.filter_passed == 1


@pytest.mark.asyncio
async def test_stage_records_entry_rejected_with_gate_reason(db_session):
    """게이트 탈락도 pipeline_id 와 차단 사유를 남기고 filter_passed 는 0 이다."""
    engine = _engine(db_session)
    engine._dart.search_disclosures = AsyncMock(return_value=[FILING])
    # 거래대금 5억 < 하한 10억 → 유동성 미달
    engine._get_kis_stock = AsyncMock(return_value=_kis_with_bars(10_000, 50_000))

    await engine._poll_and_stage(NOW)

    detail = (await db_session.execute(select(ScanDetail))).scalars().one()
    assert detail.phase == "entry_rejected"
    assert detail.block_reason is not None and "유동성 미달" in detail.block_reason
    assert detail.pipeline_id is not None

    scan_log = (await db_session.execute(select(ScanLog))).scalars().one()
    assert scan_log.filter_passed == 0


@pytest.mark.asyncio
async def test_auction_entry_records_entry_phase_on_candidate_pipeline(db_session):
    """매수 성공 시 candidate 와 같은 pipeline_id 로 phase='entry' 가 기록된다."""
    pipe_id = str(uuid4())
    db_session.add(
        Disclosure(
            rcept_no=FILING.rcept_no,
            stock_code=FILING.stock_code,
            corp_name=FILING.corp_name,
            report_nm=FILING.report_nm,
            rcept_dt=FILING.rcept_dt,
            corp_cls=FILING.corp_cls,
            event_type="free_issue",
            is_actionable=False,
            trading_mode="mock",
        )
    )
    await record_scan_detail(
        db_session,
        scan_log_id=str(uuid4()),
        stock_code=FILING.stock_code,
        stock_name=FILING.corp_name,
        phase="candidate",
        trading_mode="mock",
        strategy_type="free_issue",
        pipeline_id=pipe_id,
    )
    await db_session.commit()

    engine = _engine(db_session)
    engine._portfolio = MagicMock()
    engine._portfolio.get_holdings_count = AsyncMock(return_value=0)
    engine._portfolio.get_holding = AsyncMock(return_value=None)
    engine._capital_manager = MagicMock()
    engine._capital_manager.allocate_batch = AsyncMock(return_value={FILING.stock_code: 1_000_000})
    kis = MagicMock()
    kis.get_price = AsyncMock(return_value=SimpleNamespace(current_price=10_000))
    engine._get_kis_stock = AsyncMock(return_value=kis)
    engine._execute_buy = AsyncMock(return_value=SimpleNamespace(status="filled"))

    await engine._auction_entry(NOW)

    entry = (await db_session.execute(select(ScanDetail).where(ScanDetail.phase == "entry"))).scalars().one()
    assert entry.pipeline_id == pipe_id
    assert entry.price_at_event == 10_000
    assert entry.strategy_type == "free_issue"
