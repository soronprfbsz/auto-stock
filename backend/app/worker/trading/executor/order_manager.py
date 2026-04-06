"""주문 실행 관리 — 단일 전략용"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.common.telegram import notify_trade_complete
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.executor.base_executor import BaseOrderExecutor


class OrderManager(BaseOrderExecutor):
    """단일 전략용 주문 실행"""

    def __init__(
        self, kis_stock: KisDomesticStock, db: AsyncSession, strategy_type: str = "swing",
        trading_mode: str = "mock",
    ) -> None:
        super().__init__(kis_stock, db)
        self._strategy_type = strategy_type
        self._trading_mode = trading_mode

    async def execute_buy(
        self,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
    ):
        stock_name = await self.resolve_name(stock_code, stock_name)
        await self.register_stock(stock_code, stock_name)
        return await self.execute_order(
            self._strategy_type,
            stock_code,
            stock_name,
            "buy",
            quantity,
            price,
            ai_decision_id,
            estimated_price,
            trading_mode=self._trading_mode,
        )

    async def execute_sell(
        self,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
    ):
        stock_name = await self.resolve_name(stock_code, stock_name)

        # 매도 전 holding 조회 (텔레그램 알림용)
        holding = (
            await self._db.execute(
                select(Holding).where(
                    Holding.stock_code == stock_code,
                    Holding.strategy_type == self._strategy_type,
                    Holding.trading_mode == self._trading_mode,
                )
            )
        ).scalar_one_or_none()
        buy_avg = holding.average_buy_price if holding else (estimated_price or price)
        buy_qty = holding.quantity if holding else quantity

        record_price = estimated_price if estimated_price > 0 else price
        trade = await self.execute_order(
            self._strategy_type,
            stock_code,
            stock_name,
            "sell",
            quantity,
            price,
            ai_decision_id,
            estimated_price,
            trading_mode=self._trading_mode,
        )

        if trade.status in ("filled", "simulated"):
            await notify_trade_complete(
                stock_name,
                stock_code,
                buy_price=buy_avg,
                buy_quantity=buy_qty,
                sell_price=record_price,
                sell_quantity=quantity,
            )
        return trade
