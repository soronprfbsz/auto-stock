"""price_backfill 1/2/3/5/10분 후 가격 백필 테스트.

스캘핑 holding period(180~240초) 분석을 위한 1/2/3분 컬럼 추가 후,
backfill 배치가 price_history 에서 모든 offset 을 한 번에 채우는지 검증.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import Column, String, Table
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.common.database import Base


# SQLite 는 JSONB 미지원 — JSON 으로 컴파일 (테스트 환경에서만 적용)
@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(_type, _compiler, **_kw):
    return "JSON"


# scan_detail FK (strategy_config, ai_decision) 가 metadata 에 등록되어야 create_all 통과.
# 본 테스트는 backfill 의 컬럼 채움 로직만 검증하므로 stub 으로 충분.
_strategy_config_stub = Table(
    "strategy_config",
    Base.metadata,
    Column("id", String, primary_key=True),
    keep_existing=True,
)
_ai_decision_stub = Table(
    "ai_decision",
    Base.metadata,
    Column("id", String, primary_key=True),
    keep_existing=True,
)

from app.domains.scan_detail.models import ScanDetail  # noqa: E402
from app.domains.scan_log.models import ScanLog  # noqa: E402
from app.domains.stock.models import PriceHistory  # noqa: E402
from app.worker.trading.jobs.price_backfill import backfill_prices  # noqa: E402


@pytest_asyncio.fixture
async def bf_session():
    """backfill 테스트 전용 세션 — scan_log/scan_detail/price_history + FK stub 생성."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    _strategy_config_stub,
                    _ai_decision_stub,
                    ScanLog.__table__,
                    ScanDetail.__table__,
                    PriceHistory.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _make_scan_detail(*, code: str, scan_log_id: str, price_at_event: int, created_at: datetime) -> ScanDetail:
    return ScanDetail(
        id=str(uuid4()),
        scan_log_id=scan_log_id,
        stock_code=code,
        stock_name="테스트",
        phase="entry",
        price_at_event=price_at_event,
        strategy_type="scalping",
        trading_mode="mock",
        created_at=created_at,
    )


def _make_price(*, code: str, price: int, recorded_at: datetime) -> PriceHistory:
    return PriceHistory(
        id=str(uuid4()),
        stock_code=code,
        price=price,
        volume=100,
        recorded_at=recorded_at,
    )


@pytest.mark.asyncio
async def test_backfill_populates_all_short_offsets(bf_session):
    """price_history 가 1/2/3분 시점에 있으면 backfill 이 세 컬럼 모두 채운다."""
    # scan_log FK 회피용 — scan_detail 의 scan_log_id 는 nullable 아니지만 FK
    # cascade 옆길로 직접 INSERT 는 SQLite memory 에선 통과한다.
    sl = ScanLog(id=str(uuid4()), strategy_type="scalping", trading_mode="mock")
    bf_session.add(sl)
    await bf_session.flush()

    code = "005930"
    base = datetime.now(timezone.utc) - timedelta(minutes=20)  # 12분 컷오프 통과

    sd = _make_scan_detail(code=code, scan_log_id=sl.id, price_at_event=10000, created_at=base)
    bf_session.add(sd)

    # 1/2/3/5/10분 시점 가격
    bf_session.add_all(
        [
            _make_price(code=code, price=10100, recorded_at=base + timedelta(minutes=1)),
            _make_price(code=code, price=10150, recorded_at=base + timedelta(minutes=2)),
            _make_price(code=code, price=10200, recorded_at=base + timedelta(minutes=3)),
            _make_price(code=code, price=10300, recorded_at=base + timedelta(minutes=5)),
            _make_price(code=code, price=10400, recorded_at=base + timedelta(minutes=10)),
        ]
    )
    await bf_session.commit()

    updated = await backfill_prices(bf_session, batch_size=10)
    assert updated == 1

    await bf_session.refresh(sd)
    assert sd.price_after_1m == 10100
    assert sd.price_after_2m == 10150
    assert sd.price_after_3m == 10200
    assert sd.price_after_5m == 10300
    assert sd.price_after_10m == 10400


@pytest.mark.asyncio
async def test_backfill_skips_already_populated_offsets(bf_session):
    """이미 채워진 컬럼은 덮어쓰지 않고 비어있는 것만 채운다 (idempotent)."""
    sl = ScanLog(id=str(uuid4()), strategy_type="scalping", trading_mode="mock")
    bf_session.add(sl)
    await bf_session.flush()

    code = "000660"
    base = datetime.now(timezone.utc) - timedelta(minutes=20)

    sd = _make_scan_detail(code=code, scan_log_id=sl.id, price_at_event=50000, created_at=base)
    sd.price_after_1m = 50500  # 이미 채워짐 (다른 값으로)
    sd.price_after_5m = 51000  # 이미 채워짐
    bf_session.add(sd)

    bf_session.add_all(
        [
            _make_price(code=code, price=99999, recorded_at=base + timedelta(minutes=1)),
            _make_price(code=code, price=99999, recorded_at=base + timedelta(minutes=2)),
            _make_price(code=code, price=51500, recorded_at=base + timedelta(minutes=3)),
            _make_price(code=code, price=99999, recorded_at=base + timedelta(minutes=5)),
            _make_price(code=code, price=52000, recorded_at=base + timedelta(minutes=10)),
        ]
    )
    await bf_session.commit()

    await backfill_prices(bf_session, batch_size=10)
    await bf_session.refresh(sd)

    # 이미 채워진 컬럼은 그대로
    assert sd.price_after_1m == 50500
    assert sd.price_after_5m == 51000
    # 비어있던 컬럼은 새로 채워짐
    assert sd.price_after_2m == 99999
    assert sd.price_after_3m == 51500
    assert sd.price_after_10m == 52000


@pytest.mark.asyncio
async def test_backfill_short_offset_uses_tighter_tolerance(bf_session):
    """1분 컬럼은 ±15초 윈도우 — 30초 떨어진 가격은 매칭 거부 (해상도 보호)."""
    sl = ScanLog(id=str(uuid4()), strategy_type="scalping", trading_mode="mock")
    bf_session.add(sl)
    await bf_session.flush()

    code = "005380"
    base = datetime.now(timezone.utc) - timedelta(minutes=20)

    sd = _make_scan_detail(code=code, scan_log_id=sl.id, price_at_event=200000, created_at=base)
    bf_session.add(sd)

    # 1분 시점에서 25초 떨어진 가격만 존재 (±15초 밖)
    # 5분 시점에서 25초 떨어진 가격 (±30초 안)
    bf_session.add_all(
        [
            _make_price(code=code, price=201000, recorded_at=base + timedelta(minutes=1, seconds=25)),
            _make_price(code=code, price=205000, recorded_at=base + timedelta(minutes=5, seconds=25)),
        ]
    )
    await bf_session.commit()

    await backfill_prices(bf_session, batch_size=10)
    await bf_session.refresh(sd)

    assert sd.price_after_1m is None  # ±15초 밖이라 거부
    assert sd.price_after_5m == 205000  # ±30초 안이라 매칭
