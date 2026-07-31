from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.domains.portfolio.models import Holding
from app.domains.trade.models import Trade
from app.worker.trading.core.multi_engine import MultiStrategyEngine


class _ScalarResult:
    def __init__(self, value):
        self._value = value

    def scalar_one_or_none(self):
        return self._value

    def scalar(self):
        return self._value

    def scalars(self):
        return self

    def all(self):
        return self._value


class _FakeDB:
    def __init__(
        self,
        holdings=None,
        latest_buy=None,
        today_sell=None,
        recent_trade=None,
        net_open_strategy=None,
        multi_strategy_codes=None,
    ):
        self.holdings = holdings or []
        self.latest_buy = latest_buy
        self.today_sell = today_sell
        self.recent_trade = recent_trade
        self.net_open_strategy = net_open_strategy
        # _multi_strategy_buy_codes 쿼리(GROUP BY stock_code + HAVING distinct strategy>1)가
        # 반환할 stock_code 목록. 기본 빈 목록 = 멀티 전략 종목 없음(skip_avg_sync 미발동).
        self.multi_strategy_codes = multi_strategy_codes or []
        self.added = []
        self.deleted = []
        self.committed = False

    async def execute(self, stmt):
        text = str(stmt)
        if "FROM holding" in text:
            return _ScalarResult(self.holdings)
        # net-open 우선 쿼리(전략별 GROUP BY) — 실제 잔여 포지션 보유 전략. coalesce 도 쓰므로
        # 아래 수량 aggregate 분기보다 먼저 라우팅한다.
        if "FROM trade" in text and "GROUP BY trade.strategy_type" in text:
            return _ScalarResult(self.net_open_strategy)
        # 멀티 전략 매수 종목 집합 쿼리 — GROUP BY stock_code + HAVING distinct strategy>1.
        # .scalars().all() 이 stock_code 리스트를 반환해야 한다(이전엔 라우팅 누락으로
        # latest_buy(Trade) 분기로 빠져 set 컴프리헨션에서 TypeError).
        if "FROM trade" in text and "GROUP BY trade.stock_code" in text:
            return _ScalarResult(self.multi_strategy_codes)
        # aggregate 쿼리 (coalesce/sum) — buy/sell 수량을 숫자로 반환
        if "coalesce" in text.lower() and "FROM trade" in text:
            self._agg_call_count = getattr(self, "_agg_call_count", 0) + 1
            if self._agg_call_count % 2 == 1:
                return _ScalarResult(self.latest_buy.quantity if self.latest_buy else 0)
            return _ScalarResult(self.today_sell.quantity if self.today_sell else 0)
        if (
            "FROM trade" in text
            and "trade.strategy_type IS NOT NULL" in text
            and "ORDER BY trade.created_at DESC" in text
            and "trade.side = :side_1" not in text
        ):
            return _ScalarResult(self.recent_trade)
        if "FROM trade" in text and "trade.side = :side_1" in text:
            return _ScalarResult(self.latest_buy)
        if "FROM trade" in text and "trade.side = :side_1" not in text:
            return _ScalarResult(self.today_sell)
        return _ScalarResult(None)

    def add(self, obj):
        self.added.append(obj)

    async def delete(self, obj):
        self.deleted.append(obj)

    async def commit(self):
        self.committed = True


class _FakeKisStock:
    def __init__(
        self,
        stock_code="046970",
        stock_name="우리로",
        quantity=115,
        average_price=7900,
        empty=False,
        sellable_quantity=None,
    ):
        self.stock_code = stock_code
        self.stock_name = stock_name
        self.quantity = quantity
        self.average_price = average_price
        self._empty = empty
        self.sellable_quantity = sellable_quantity if sellable_quantity is not None else quantity

    async def get_balance(self):
        if self._empty:
            return SimpleNamespace(items=[])
        item = SimpleNamespace(
            stock_code=self.stock_code,
            stock_name=self.stock_name,
            quantity=self.quantity,
            sellable_quantity=self.sellable_quantity,
            average_price=self.average_price,
        )
        return SimpleNamespace(items=[item])


@pytest.mark.asyncio
async def test_sync_holdings_restores_position_even_with_recent_sell_history():
    latest_buy = Trade(
        stock_code="046970",
        stock_name="우리로",
        side="buy",
        order_type="market",
        quantity=126,
        price=7900,
        total_amount=995400,
        status="filled",
        strategy_type="scalping",
        trading_mode="mock",
        created_at=datetime.now(timezone.utc),
    )
    # scalping 이 매수(filled)했고 KIS 잔고가 살아 있으므로 net-open=126>0 → "scalping" 귀속.
    db = _FakeDB(holdings=[], latest_buy=latest_buy, recent_trade=latest_buy, net_open_strategy="scalping")
    engine = MultiStrategyEngine(db, redis_client=None)

    changed = await engine._sync_holdings_with_kis(_FakeKisStock(), is_mock=True)

    assert changed == 1
    assert db.committed is True
    assert len(db.added) == 1
    restored = db.added[0]
    assert isinstance(restored, Holding)
    assert restored.stock_code == "046970"
    assert restored.quantity == 115
    assert restored.strategy_type == "scalping"
    assert restored.trading_mode == "mock"


@pytest.mark.asyncio
async def test_sync_holdings_restores_strategy_from_recent_sell_when_buy_missing():
    recent_sell = Trade(
        stock_code="Q530107",
        stock_name="삼성 인버스 2X 코스닥150 선물 ETN",
        side="sell",
        order_type="market",
        quantity=10,
        price=10100,
        total_amount=101000,
        status="filled",
        strategy_type="scalping",
        trading_mode="mock",
        created_at=datetime.now(timezone.utc),
    )
    db = _FakeDB(holdings=[], recent_trade=recent_sell)
    engine = MultiStrategyEngine(db, redis_client=None)

    changed = await engine._sync_holdings_with_kis(
        _FakeKisStock(
            stock_code="530107",
            stock_name="삼성 인버스 2X 코스닥150 선물 ETN",
            quantity=43,
            average_price=2650,
        ),
        is_mock=True,
    )

    assert changed == 1
    assert db.committed is True
    restored = db.added[0]
    assert restored.stock_code == "530107"
    assert restored.strategy_type == "scalping"


@pytest.mark.asyncio
async def test_sync_holdings_preserves_strategy_quantities_for_same_stock():
    scalping_holding = Holding(
        stock_code="005930",
        stock_name="삼성전자",
        strategy_type="scalping",
        quantity=10,
        average_buy_price=70000,
        trading_mode="mock",
    )
    swing_holding = Holding(
        stock_code="005930",
        stock_name="삼성전자",
        strategy_type="swing",
        quantity=5,
        average_buy_price=71000,
        trading_mode="mock",
    )
    db = _FakeDB(holdings=[scalping_holding, swing_holding])
    engine = MultiStrategyEngine(db, redis_client=None)

    changed = await engine._sync_holdings_with_kis(
        _FakeKisStock(
            stock_code="005930",
            stock_name="삼성전자",
            quantity=15,
            average_price=70333,
        ),
        is_mock=True,
    )

    assert changed == 0
    # "아무것도 쓰지 않았다"를 commit 플래그로 보던 것을 실제 쓰기 여부로 바꾼다 —
    # 변경이 없어도 SELECT 로 열린 트랜잭션은 닫아야 하므로 commit 자체는 항상 돈다
    # (2026-07-31 idle-in-transaction 누수 수정). 검증 의도는 그대로다.
    assert db.added == []
    assert db.deleted == []
    assert scalping_holding.quantity == 10
    assert scalping_holding.average_buy_price == 70000
    assert swing_holding.quantity == 5
    assert swing_holding.average_buy_price == 71000


@pytest.mark.asyncio
async def test_sync_holdings_deletes_stale_strategy_when_subset_matches_kis_quantity():
    scalping_holding = Holding(
        stock_code="203650",
        stock_name="드림시큐리티",
        strategy_type="scalping",
        quantity=1093,
        average_buy_price=1829,
        trading_mode="mock",
    )
    breakout_holding = Holding(
        stock_code="203650",
        stock_name="드림시큐리티",
        strategy_type="breakout",
        quantity=177,
        average_buy_price=1846,
        trading_mode="mock",
    )
    db = _FakeDB(holdings=[scalping_holding, breakout_holding])
    engine = MultiStrategyEngine(db, redis_client=None)

    changed = await engine._sync_holdings_with_kis(
        _FakeKisStock(
            stock_code="203650",
            stock_name="드림시큐리티",
            quantity=177,
            average_price=1846,
        ),
        is_mock=True,
    )

    assert changed == 1
    assert db.committed is True
    assert scalping_holding in db.deleted
    assert breakout_holding not in db.deleted
    assert breakout_holding.quantity == 177


@pytest.mark.asyncio
async def test_sync_holdings_deletes_mock_ghost_when_today_sell_exists():
    existing = Holding(
        stock_code="321260",
        stock_name="프로이천",
        strategy_type="scalping",
        quantity=367,
        average_buy_price=2720,
        trading_mode="mock",
    )
    today_buy = Trade(
        stock_code="321260",
        stock_name="프로이천",
        side="buy",
        order_type="market",
        quantity=367,
        price=2720,
        total_amount=998240,
        status="filled",
        strategy_type="scalping",
        trading_mode="mock",
        created_at=datetime.now(timezone.utc),
    )
    today_sell = Trade(
        stock_code="321260",
        stock_name="프로이천",
        side="sell",
        order_type="market",
        quantity=367,
        price=2725,
        total_amount=1000075,
        status="filled",
        strategy_type="scalping",
        trading_mode="mock",
        created_at=datetime.now(timezone.utc),
    )
    db = _FakeDB(holdings=[existing], latest_buy=today_buy, today_sell=today_sell)
    engine = MultiStrategyEngine(db, redis_client=None)

    changed = await engine._sync_holdings_with_kis(_FakeKisStock(empty=True), is_mock=True)

    assert changed == 1
    assert db.committed is True
    assert existing in db.deleted


@pytest.mark.asyncio
async def test_liquidate_inactive_holdings_skips_unknown(monkeypatch):
    holding = Holding(
        stock_code="530107",
        stock_name="삼성 인버스 2X 코스닥150 선물 ETN",
        strategy_type="unknown",
        quantity=43,
        average_buy_price=2650,
        trading_mode="mock",
    )
    db = _FakeDB(holdings=[holding])
    engine = MultiStrategyEngine(db, redis_client=None)

    async def _fake_mode(_redis):
        return "mock"

    class _FakeExecutor:
        called = False

        def __init__(self, kis_stock, session):
            pass

        async def execute_order(self, *args, **kwargs):
            _FakeExecutor.called = True
            raise AssertionError("unknown holding should not be auto-liquidated")

    monkeypatch.setattr("app.worker.trading.core.multi_engine.get_trading_mode", _fake_mode)
    monkeypatch.setattr("app.worker.trading.executor.base_executor.BaseOrderExecutor", _FakeExecutor)

    await engine._liquidate_inactive_holdings(kis_stock=None, active_types={"scalping"})

    assert _FakeExecutor.called is False
    assert db.deleted == []
