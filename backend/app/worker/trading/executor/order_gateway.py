"""KIS 주문 직렬화 게이트웨이 — 종목별 잠금으로 동시 주문 충돌 방지"""

import asyncio

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.notification.telegram import notify_buy_complete, notify_trade_complete
from app.common.stock.code import normalize_stock_code
from app.domains.portfolio.models import Holding
from app.domains.trade.models import Trade
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.executor.base_executor import BaseOrderExecutor


class SharedOrderGateway:
    """전략 간 공유 주문 게이트웨이 — asyncio.Lock으로 종목별 직렬화"""

    def __init__(self, kis_stock: KisDomesticStock, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._executor = BaseOrderExecutor(kis_stock, db)
        self._db = db
        self._trading_mode = trading_mode
        self._stock_locks: dict[str, asyncio.Lock] = {}

    def _get_lock(self, stock_code: str) -> asyncio.Lock:
        normalized_code = normalize_stock_code(stock_code)
        if normalized_code not in self._stock_locks:
            self._stock_locks[normalized_code] = asyncio.Lock()
        return self._stock_locks[normalized_code]

    async def execute_buy(
        self,
        strategy_type: str,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
        trade_reason: str | None = None,
    ):
        async with self._get_lock(stock_code):
            stock_name = await self._executor.resolve_name(stock_code, stock_name)
            await self._executor.register_stock(stock_code, stock_name)
            trade = await self._executor.execute_order(
                strategy_type,
                stock_code,
                stock_name,
                "buy",
                quantity,
                price,
                ai_decision_id,
                estimated_price,
                trading_mode=self._trading_mode,
                trade_reason=trade_reason,
            )

            if trade.status in ("filled", "simulated"):
                await notify_buy_complete(
                    stock_name,
                    stock_code,
                    price=trade.price,
                    quantity=trade.quantity,
                    strategy_type=strategy_type,
                    trade_reason=trade_reason,
                )
            return trade

    async def execute_sell(
        self,
        strategy_type: str,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
        trade_reason: str | None = None,
    ):
        async with self._get_lock(stock_code):
            stock_name = await self._executor.resolve_name(stock_code, stock_name)
            normalized_code = normalize_stock_code(stock_code)

            holding = (
                await self._db.execute(
                    select(Holding).where(
                        Holding.stock_code == normalized_code,
                        Holding.strategy_type == strategy_type,
                        Holding.trading_mode == self._trading_mode,
                    )
                )
            ).scalar_one_or_none()
            if not holding or holding.quantity <= 0:
                trade = Trade(
                    stock_code=normalized_code,
                    stock_name=stock_name,
                    side="sell",
                    order_type="market" if price == 0 else "limit",
                    quantity=quantity,
                    price=estimated_price or price,
                    total_amount=(estimated_price or price) * quantity,
                    status="rejected",
                    strategy_type=strategy_type,
                    ai_decision_id=ai_decision_id,
                    trade_reason=trade_reason,
                    error_message="전략별 보유 수량 없음",
                    trading_mode=self._trading_mode,
                )
                self._db.add(trade)
                await self._db.commit()
                await self._db.refresh(trade)
                return trade

            if quantity > holding.quantity:
                quantity = holding.quantity

            buy_avg = holding.average_buy_price if holding else (estimated_price or price)
            buy_qty = holding.quantity if holding else quantity

            trade = await self._executor.execute_order(
                strategy_type,
                stock_code,
                stock_name,
                "sell",
                quantity,
                price,
                ai_decision_id,
                estimated_price,
                trading_mode=self._trading_mode,
                trade_reason=trade_reason,
            )

            if trade.status in ("filled", "simulated"):
                await notify_trade_complete(
                    stock_name,
                    stock_code,
                    buy_price=buy_avg,
                    buy_quantity=buy_qty,
                    sell_price=trade.price,
                    sell_quantity=trade.quantity,
                    strategy_type=strategy_type,
                    trade_reason=trade_reason,
                )
            return trade
