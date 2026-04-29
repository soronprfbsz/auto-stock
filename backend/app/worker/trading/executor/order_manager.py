"""주문 실행 관리 — 단일 전략용"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.notification.telegram import notify_trade_complete
from app.common.stock.code import normalize_stock_code
from app.domains.portfolio.models import Holding
from app.domains.trade.models import Trade
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.core import defaults as trading_defaults
from app.worker.trading.executor.base_executor import DEFAULT_BUY_MAX_RETRIES, BaseOrderExecutor

SELL_SUCCESS_STATUSES = getattr(
    trading_defaults,
    "SELL_SUCCESS_STATUSES",
    getattr(trading_defaults, "FILLED_STATUSES", ("filled", "simulated")),
)


class OrderManager(BaseOrderExecutor):
    """단일 전략용 주문 실행"""

    def __init__(
        self,
        kis_stock: KisDomesticStock,
        db: AsyncSession,
        strategy_type: str = "swing",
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
        max_retries: int = DEFAULT_BUY_MAX_RETRIES,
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
            max_buy_retries=max_retries,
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
        normalized_code = normalize_stock_code(stock_code)

        # 매도 전 holding 조회 (텔레그램 알림용)
        holding = (
            await self._db.execute(
                select(Holding).where(
                    Holding.stock_code == normalized_code,
                    Holding.strategy_type == self._strategy_type,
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
                strategy_type=self._strategy_type,
                ai_decision_id=ai_decision_id,
                error_message="전략별 보유 수량 없음",
                trading_mode=self._trading_mode,
            )
            self._db.add(trade)
            await self._db.commit()
            await self._db.refresh(trade)
            return trade

        if quantity > holding.quantity:
            quantity = holding.quantity

        buy_avg = holding.average_buy_price
        buy_qty = holding.quantity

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

        if trade.status in SELL_SUCCESS_STATUSES:
            await notify_trade_complete(
                stock_name,
                stock_code,
                buy_price=buy_avg,
                buy_quantity=buy_qty,
                sell_price=trade.price,
                sell_quantity=trade.quantity,
            )
        return trade
