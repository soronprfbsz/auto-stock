"""holding_sync — 미체결 매도로 잠긴(sellable=0) 보유를 삭제하지 않는다.

회귀 방지(2026-06-18 한화생명 088350): 오버나이트 전략(pullback)이 전날 매수한
포지션을 당일 limit 매도했으나 미체결(unconfirmed)이면, KIS가 그 주문에 수량을
잠가 sellable_quantity=0/quantity>0 으로 보고한다. sync_with_kis 의 sellable=0
분기가 이를 "전량 매도됨(결제 미완료)"으로 오판해 내부 holding 을 삭제하면, 엔진이
포지션을 잃어 청산 재시도를 못 하고 장 마감 후에야 재생성된다(매도 영구 누락).

핵심: 보호 가드가 ①당일 거래만 보고(오버나이트 매수는 전날이라 제외) ②unconfirmed
매도를 포지션 차감으로 카운트 → 멀쩡한 보유를 삭제. 전 기간 confirmed net-open
(매수 filled/sim/unconfirmed − 매도 filled/sim)으로 판단해야 한다.
"""

from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
import pytest_asyncio
from sqlalchemy import Column, String, Table, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.common.database import Base

# Trade.ai_decision_id FK 해소용 스텁 (conftest 의 strategy_config 패턴과 동일)
Table("ai_decision", Base.metadata, Column("id", String, primary_key=True), keep_existing=True)

from app.domains.portfolio.models import Holding  # noqa: E402
from app.domains.trade.models import Trade  # noqa: E402
from app.worker.trading.executor.holding_sync import HoldingSync  # noqa: E402


@pytest_asyncio.fixture
async def db():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(
                c,
                tables=[
                    Base.metadata.tables["ai_decision"],
                    Holding.__table__,
                    Trade.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()


def _kis_locked():
    """KIS 잔고: 088350 189주 보유하나 미체결 매도주문에 잠겨 sellable=0."""

    class _Kis:
        async def get_balance(self):
            item = SimpleNamespace(
                stock_code="088350",
                stock_name="한화생명",
                quantity=189,
                sellable_quantity=0,
                average_price=5700,
            )
            return SimpleNamespace(items=[item])

    return _Kis()


async def _seed_holding(db):
    db.add(
        Holding(
            stock_code="088350",
            stock_name="한화생명",
            strategy_type="pullback",
            quantity=189,
            average_buy_price=5700,
            trading_mode="real",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
    )


async def _seed_overnight_buy(db):
    """전날 체결 매수 (오버나이트 진입)."""
    db.add(
        Trade(
            stock_code="088350",
            stock_name="한화생명",
            side="buy",
            order_type="limit",
            quantity=189,
            price=5700,
            total_amount=1077300,
            status="filled",
            strategy_type="pullback",
            trading_mode="real",
            created_at=datetime.now(timezone.utc) - timedelta(days=1),
            updated_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
    )


@pytest.mark.asyncio
async def test_preserves_holding_when_sell_unconfirmed_locks_shares(db):
    """전날 매수 + 당일 미체결 매도 → sellable=0 이어도 보유 보존(삭제 금지)."""
    await _seed_holding(db)
    await _seed_overnight_buy(db)
    db.add(
        Trade(
            stock_code="088350",
            stock_name="한화생명",
            side="sell",
            order_type="limit",
            quantity=189,
            price=5600,
            total_amount=1058400,
            status="unconfirmed",  # KIS 미체결 — 주문이 수량을 잠가 sellable=0
            strategy_type="pullback",
            trading_mode="real",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
    )
    await db.commit()

    await HoldingSync(db, redis_client=None).sync_with_kis(_kis_locked(), is_mock=False)

    remaining = (await db.execute(select(Holding).where(Holding.stock_code == "088350"))).scalars().all()
    assert len(remaining) == 1, "미체결 매도로 잠긴 보유는 삭제되면 안 된다(엔진이 청산 재시도 가능해야)"
    assert remaining[0].quantity == 189


@pytest.mark.asyncio
async def test_deletes_holding_when_sell_confirmed_filled(db):
    """대조군: 매도가 실제 체결(filled)됐으면 net-open=0 → sellable=0 정리 정상 동작."""
    await _seed_holding(db)
    await _seed_overnight_buy(db)
    db.add(
        Trade(
            stock_code="088350",
            stock_name="한화생명",
            side="sell",
            order_type="limit",
            quantity=189,
            price=5600,
            total_amount=1058400,
            status="filled",  # 실제 체결 — net-open=0
            strategy_type="pullback",
            trading_mode="real",
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
    )
    await db.commit()

    await HoldingSync(db, redis_client=None).sync_with_kis(_kis_locked(), is_mock=False)

    remaining = (await db.execute(select(Holding).where(Holding.stock_code == "088350"))).scalars().all()
    assert len(remaining) == 0, "실제 체결된 매도 후 sellable=0 은 결제지연 정리 대상"
