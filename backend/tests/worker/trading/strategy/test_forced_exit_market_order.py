"""강제청산(손절·시간만료)은 시장가 주문으로 체결을 보장한다.

회귀 방지(2026-06-18 한화생명 088350): pullback 시간만료 청산이 limit 주문(현재가)을
냈는데 가격이 그 아래로 빠져 미체결 → 포지션이 청산되지 않고 다음 날로 이월됐다.
강제청산(반드시 빠져야 하는 손절/시간만료)은 가격보다 체결 보장이 우선이므로 시장가
(price=0 → KIS ORD_DVSN=01)로 낸다. 익절(원하는 가격에 파는 것)은 limit 유지.

_sell_all 은 pullback·closing_price(=breakout 별칭) 공통 전량매도 헬퍼.
"""

from types import SimpleNamespace

import pytest

from app.worker.trading.strategy.closing_price.engine import ClosingPriceEngine
from app.worker.trading.strategy.pullback.engine import PullbackEngine

_ENGINES = [
    (PullbackEngine, "app.worker.trading.strategy.pullback.engine"),
    (ClosingPriceEngine, "app.worker.trading.strategy.closing_price.engine"),
]


class _SellRecorder:
    """self._execute_sell 대체 — 전달된 price/estimated_price 를 기록하고 매매 후속처리는 스킵."""

    def __init__(self):
        self.calls = []

    async def __call__(self, stock_code, quantity, price, **kwargs):
        self.calls.append({"price": price, "estimated_price": kwargs.get("estimated_price"), "quantity": quantity})
        # status 가 SELL_SUCCESS 가 아니면 _sell_all 의 capital/risk 후속처리를 타지 않는다.
        return SimpleNamespace(status="rejected", price=price, quantity=quantity, total_amount=0)


async def _stub_resolve_name(*_args, **_kwargs):
    return "테스트종목"


def _engine(engine_cls):
    e = object.__new__(engine_cls)  # 무거운 __init__ 우회
    e._strategy_type = engine_cls.__name__
    e._db = None
    rec = _SellRecorder()
    e._execute_sell = rec
    return e, rec


def _holding():
    return SimpleNamespace(stock_code="088350", quantity=189, average_buy_price=5700)


@pytest.mark.asyncio
@pytest.mark.parametrize("engine_cls,modpath", _ENGINES)
async def test_forced_exit_uses_market_order(engine_cls, modpath, monkeypatch):
    """market=True(손절·시간만료) → price=0(시장가), estimated_price=현재가."""
    monkeypatch.setattr(f"{modpath}.resolve_stock_name", _stub_resolve_name)
    e, rec = _engine(engine_cls)

    await e._sell_all(_holding(), 5600, None, "시간만료 11:00 pnl=-1.1%", market=True)

    assert rec.calls, "_execute_sell 가 호출돼야 한다"
    assert rec.calls[0]["price"] == 0, "강제청산은 시장가(price=0)여야 미체결 방지"
    assert rec.calls[0]["estimated_price"] == 5600, "기록·P&L용 추정가는 현재가"
    assert rec.calls[0]["quantity"] == 189


@pytest.mark.asyncio
@pytest.mark.parametrize("engine_cls,modpath", _ENGINES)
async def test_non_forced_exit_keeps_limit_order(engine_cls, modpath, monkeypatch):
    """market 미지정(기본) → limit(현재가) 유지 — 익절 등 가격이 중요한 청산."""
    monkeypatch.setattr(f"{modpath}.resolve_stock_name", _stub_resolve_name)
    e, rec = _engine(engine_cls)

    await e._sell_all(_holding(), 5600, None, "익절 5.0%")

    assert rec.calls[0]["price"] == 5600, "비강제(익절)는 limit(현재가) 유지"
