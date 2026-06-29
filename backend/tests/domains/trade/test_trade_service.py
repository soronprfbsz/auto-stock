from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest

from app.domains.trade.services import TradeService


class StubTradeRepository:
    def __init__(self, trades):
        self._trades = trades

    async def get_filled_count_by_period(self, period_filter=None, strategy_type: str | None = None):
        return len(
            [
                t
                for t in self._trades
                if (not strategy_type or t.strategy_type == strategy_type) and (period_filter is None or True)
            ]
        )

    async def get_filled_trades_by_period(
        self, period_filter=None, side: str | None = None, strategy_type: str | None = None
    ):
        items = self._trades
        if strategy_type:
            items = [t for t in items if t.strategy_type == strategy_type]
        if side:
            items = [t for t in items if t.side == side]
        if period_filter is not None:
            items = [
                t for t in items if getattr(t, "created_at", None) and self._matches_period(t.created_at, period_filter)
            ]
        return items

    async def get_today_filled_count(self, strategy_type: str | None = None):
        return len([t for t in self._trades if (not strategy_type or t.strategy_type == strategy_type)])

    async def get_daily_trades(self, days: int = 30, strategy_type: str | None = None):
        if strategy_type:
            return [t for t in self._trades if t.strategy_type == strategy_type]
        return self._trades

    async def get_buy_avg_prices(self, strategy_type: str | None = None):
        return {"005930": 1000.0}

    async def get_sell_avg_prices(self, strategy_type: str | None = None):
        return {"005930": 1015.0}

    @staticmethod
    def _matches_period(dt: datetime, period_filter) -> bool:
        right = getattr(period_filter, "right", None)
        value = getattr(right, "value", None)
        if isinstance(value, datetime):
            return dt >= value
        return True


@pytest.mark.asyncio
async def test_get_stats_filters_by_strategy_type():
    now = datetime.now(timezone.utc)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=5),
            executed_at=now - timedelta(minutes=5),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=1020,
            quantity=10,
            created_at=now - timedelta(minutes=4),
            executed_at=now - timedelta(minutes=4),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="b2",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=3),
            executed_at=now - timedelta(minutes=3),
            status="filled",
            strategy_type="swing",
        ),
        SimpleNamespace(
            id="s2",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=980,
            quantity=10,
            created_at=now - timedelta(minutes=2),
            executed_at=now - timedelta(minutes=2),
            status="filled",
            strategy_type="swing",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats(strategy_type="scalping")

    assert stats["total_trades"] == 1
    assert stats["win_count"] == 1
    assert stats["loss_count"] == 0


@pytest.mark.asyncio
async def test_get_stats_by_stock_filters_by_strategy_type():
    now = datetime.now(timezone.utc)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=5),
            executed_at=now - timedelta(minutes=5),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=1020,
            quantity=10,
            created_at=now - timedelta(minutes=4),
            executed_at=now - timedelta(minutes=4),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="b2",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=3),
            executed_at=now - timedelta(minutes=3),
            status="filled",
            strategy_type="swing",
        ),
        SimpleNamespace(
            id="s2",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=980,
            quantity=10,
            created_at=now - timedelta(minutes=2),
            executed_at=now - timedelta(minutes=2),
            status="filled",
            strategy_type="swing",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats_by_stock(strategy_type="scalping")

    assert len(stats) == 1
    assert stats[0]["strategy_type"] == "scalping"
    assert stats[0]["total_trades"] == 1
    assert stats[0]["win_count"] == 1


@pytest.mark.asyncio
async def test_get_stats_by_stock_filters_today_sell_matches():
    now = datetime.now(timezone.utc)
    yesterday = now - timedelta(days=1)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="005930",
            stock_name="삼성전자",
            side="buy",
            price=1000,
            quantity=10,
            created_at=yesterday,
            executed_at=yesterday,
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="005930",
            stock_name="삼성전자",
            side="sell",
            price=1020,
            quantity=10,
            created_at=yesterday + timedelta(minutes=1),
            executed_at=yesterday + timedelta(minutes=1),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="b2",
            stock_code="000660",
            stock_name="SK하이닉스",
            side="buy",
            price=2000,
            quantity=5,
            created_at=now - timedelta(minutes=2),
            executed_at=now - timedelta(minutes=2),
            status="filled",
            strategy_type="scalping",
        ),
        SimpleNamespace(
            id="s2",
            stock_code="000660",
            stock_name="SK하이닉스",
            side="sell",
            price=2100,
            quantity=5,
            created_at=now - timedelta(minutes=1),
            executed_at=now - timedelta(minutes=1),
            status="filled",
            strategy_type="scalping",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats_by_stock(strategy_type="scalping", period="today")

    assert len(stats) == 1
    assert stats[0]["stock_code"] == "000660"
    assert stats[0]["total_trades"] == 1


@pytest.mark.asyncio
async def test_get_stats_by_stock_resolves_code_name_via_kis():
    """저장된 stock_name이 코드(숫자6자리)이고 stock 테이블에도 없으면 KIS로 보정한다.

    scalping_vwap 회귀: 개장 직후 KIS 이름 해석 실패로 trade.stock_name=코드,
    stock 테이블 미등록 상태. _fix_name으론 복구 불가 → KIS 폴백으로 종목명 표시.
    """
    now = datetime.now(timezone.utc)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="073240",
            stock_name="073240",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=5),
            executed_at=now - timedelta(minutes=5),
            status="filled",
            strategy_type="scalping_vwap",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="073240",
            stock_name="073240",
            side="sell",
            price=1010,
            quantity=10,
            created_at=now - timedelta(minutes=4),
            executed_at=now - timedelta(minutes=4),
            status="filled",
            strategy_type="scalping_vwap",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})  # stock 테이블 비어있음
    service._resolve_name_via_kis = AsyncMock(return_value="금호타이어")

    stats = await service.get_stats_by_stock(strategy_type="scalping_vwap", period="today", kis_stock=object())

    assert len(stats) == 1
    assert stats[0]["stock_code"] == "073240"
    assert stats[0]["stock_name"] == "금호타이어"
    service._resolve_name_via_kis.assert_awaited_once()  # 미해석 코드 1건만 호출


@pytest.mark.asyncio
async def test_get_stats_by_stock_keeps_code_name_without_kis():
    """kis_stock 미전달 시 기존 동작 유지 — 코드 그대로(추가 외부호출 없음)."""
    now = datetime.now(timezone.utc)
    trades = [
        SimpleNamespace(
            id="b1",
            stock_code="073240",
            stock_name="073240",
            side="buy",
            price=1000,
            quantity=10,
            created_at=now - timedelta(minutes=5),
            executed_at=now - timedelta(minutes=5),
            status="filled",
            strategy_type="scalping_vwap",
        ),
        SimpleNamespace(
            id="s1",
            stock_code="073240",
            stock_name="073240",
            side="sell",
            price=1010,
            quantity=10,
            created_at=now - timedelta(minutes=4),
            executed_at=now - timedelta(minutes=4),
            status="filled",
            strategy_type="scalping_vwap",
        ),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats_by_stock(strategy_type="scalping_vwap", period="today")

    assert stats[0]["stock_name"] == "073240"


def _trade(tid, code, side, price, qty, created_at, strategy_type="pullback"):
    return SimpleNamespace(
        id=tid,
        stock_code=code,
        stock_name="테스",
        side=side,
        price=price,
        quantity=qty,
        created_at=created_at,
        executed_at=created_at,
        status="filled",
        strategy_type=strategy_type,
        kis_order_no=None,
    )


@pytest.mark.asyncio
async def test_partial_sell_matches_recent_lot_lifo():
    """복수 lot 부분 매도 시 가장 최근 매수 lot에 매칭한다(LIFO).

    테스(095610) 회귀: 옛 10주@139,200(고아 buy) + 최근 4주@173,400 보유 상태에서
    오늘 4주를 분할익절. 선입선출(FIFO)은 싼 옛 lot(139,200)에 매칭해 +30%로 부풀렸으나,
    실제로 판 것은 최근 lot(173,400)이므로 후입선출(LIFO)로 +4%대가 맞다.
    """
    now = datetime.now(timezone.utc)
    old = now - timedelta(days=6)
    recent = now - timedelta(days=1)
    trades = [
        _trade("b_old", "095610", "buy", 139200, 10, old),
        _trade("b_recent", "095610", "buy", 173400, 4, recent),
        _trade("s1", "095610", "sell", 177800, 1, now),
        _trade("s2", "095610", "sell", 181000, 1, now + timedelta(seconds=1)),
        _trade("s3", "095610", "sell", 182500, 2, now + timedelta(seconds=2)),
    ]
    service = TradeService(db=None)
    service._repo = StubTradeRepository(trades)
    service._load_stock_name_map = AsyncMock(return_value={})

    stats = await service.get_stats_by_stock(strategy_type="pullback", period="today")

    assert len(stats) == 1
    row = stats[0]
    # LIFO: 오늘 매도 4주는 최근 lot(173,400)에 매칭 — 옛 139,200 아님
    assert row["avg_buy_price"] == 173400
    assert row["total_trades"] == 3
    # +4%대 (FIFO였다면 ~+30%)
    assert 0 < row["profit_rate"] < 10
