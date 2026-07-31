"""읽기 전용 경로가 트랜잭션을 닫지 않아 idle-in-transaction 이 쌓이던 문제.

2026-07-31 라이브 실측: `pg_stat_activity` 에 `idle in transaction` 2건이
5분 넘게 떠 있었고, 마지막 쿼리는 각각 `SELECT holding.*` 과
`SELECT trade.stock_code ...`(=`_multi_strategy_buy_codes`)였다.

원인은 두 경로 모두 **SELECT 후 변경이 없으면 commit 없이 반환**하는 것이다.
`AsyncSession` 은 SELECT 만 해도 autobegin 으로 트랜잭션을 열기 때문에, 변경이
없는 흔한 경로일수록 트랜잭션이 열린 채 다음 호출까지 남는다.

이게 왜 문제인가: 열린 트랜잭션이 `holding`·`trade` 에 ACCESS SHARE 락을 쥐고 있어
**api-server 기동 시 자동 실행되는 alembic DDL 이 대기**할 수 있고, xmin horizon 이
멈춰 autovacuum 이 무력화된다. 이 레포에 이미 기록된 실패 유형이다.

`sync_with_kis` 는 `periodic_kis_sync` 가 주기적으로 부르므로 대부분의 사이클이
변경 0(=누수 경로)이다.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor.holding_sync import HoldingSync


class _Result:
    """SQLAlchemy Result 의 `.scalars().all()` 만 흉내낸다."""

    def __init__(self, rows: list) -> None:
        self._rows = rows

    def scalars(self):
        return self

    def all(self):
        return self._rows


def _sync_with_empty_db() -> tuple[HoldingSync, MagicMock]:
    db = MagicMock()
    db.commit = AsyncMock()
    db.rollback = AsyncMock()
    db.execute = AsyncMock(return_value=_Result([]))
    return HoldingSync(db=db, redis_client=None), db


def _kis(items: list | None = None) -> MagicMock:
    kis = MagicMock()
    kis.get_balance = AsyncMock(return_value=SimpleNamespace(items=items or []))
    return kis


class TestSyncWithKisClosesTransaction:
    @pytest.mark.asyncio
    async def test_commits_even_when_nothing_changed(self):
        """★버그 본체 — 변경 0이 정상 경로인데, 그때 트랜잭션이 안 닫혔다."""
        sync, db = _sync_with_empty_db()

        changed = await sync.sync_with_kis(_kis(), is_mock=False)

        assert changed == 0
        db.commit.assert_awaited()

    @pytest.mark.asyncio
    async def test_still_reads_before_closing(self):
        """commit 을 추가해도 조회 자체는 그대로여야 한다(회귀 방지)."""
        sync, db = _sync_with_empty_db()

        await sync.sync_with_kis(_kis(), is_mock=False)

        assert db.execute.await_count >= 2  # holding 조회 + 멀티전략 trade 조회


class TestLiquidateInactiveClosesTransaction:
    @pytest.mark.asyncio
    async def test_commits_when_no_inactive_holdings(self):
        """청산 대상이 없으면 조기 반환하는데, 그 전에 SELECT 로 트랜잭션이 열린다."""
        sync, db = _sync_with_empty_db()

        await sync.liquidate_inactive(_kis(), active_types={"daytrading"}, mode="real")

        db.commit.assert_awaited()

    @pytest.mark.asyncio
    async def test_commits_when_only_unknown_strategy_holdings(self):
        """전략 미확정 보유는 청산 제외라 역시 조기 반환 경로다."""
        sync, db = _sync_with_empty_db()
        db.execute = AsyncMock(
            return_value=_Result([SimpleNamespace(strategy_type="unknown", stock_code="005930", quantity=10)])
        )

        await sync.liquidate_inactive(_kis(), active_types={"daytrading"}, mode="real")

        db.commit.assert_awaited()

    @pytest.mark.asyncio
    async def test_rolls_back_when_liquidation_raises(self, monkeypatch):
        """예외 경로에서 rollback 이 없으면 공유 세션이 abort 상태로 굳는다."""
        sync, db = _sync_with_empty_db()
        db.execute = AsyncMock(
            return_value=_Result(
                [SimpleNamespace(strategy_type="scalping", stock_code="005930", stock_name="", quantity=10)]
            )
        )

        def _boom(*a, **kw):
            raise RuntimeError("executor 생성 실패")

        monkeypatch.setattr("app.worker.trading.executor.base_executor.BaseOrderExecutor", _boom)

        await sync.liquidate_inactive(_kis(), active_types={"daytrading"}, mode="real")

        db.rollback.assert_awaited()
