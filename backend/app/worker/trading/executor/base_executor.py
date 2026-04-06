"""주문 실행 공통 베이스"""

from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trade.model import Trade
from app.common.stock_resolver import ensure_stock_registered, resolve_stock_name
from app.worker.trading.defaults import IS_DEV

logger = structlog.get_logger()


class BaseOrderExecutor:
    """OrderManager/SharedOrderGateway 공통 주문 실행 로직"""

    def __init__(self, kis_stock, db: AsyncSession) -> None:
        self._kis = kis_stock
        self._db = db

    async def resolve_name(self, stock_code: str, stock_name: str | None = None) -> str:
        if stock_name and stock_name != stock_code:
            return stock_name
        return await resolve_stock_name(self._db, stock_code, self._kis)

    async def register_stock(self, stock_code: str, stock_name: str) -> None:
        await ensure_stock_registered(self._db, stock_code, stock_name, self._kis)

    async def execute_order(
        self,
        strategy_type: str,
        stock_code: str,
        stock_name: str,
        side: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        trading_mode: str = "mock",
    ) -> Trade:
        record_price = estimated_price if estimated_price > 0 else price

        if IS_DEV:
            logger.info(
                f"{side} 주문 [DRY RUN]",
                stock_code=stock_code,
                quantity=quantity,
                price=record_price,
            )
            trade = self._build_trade(
                strategy_type,
                stock_code,
                stock_name,
                side,
                quantity,
                record_price,
                ai_decision_id,
                status="simulated",
                kis_order_no="DRY_RUN",
                trading_mode=trading_mode,
            )
        else:
            logger.info(
                f"{side} 주문 실행",
                stock_code=stock_code,
                quantity=quantity,
                price=price,
            )
            if side == "buy":
                result = await self._kis.buy_order(stock_code, quantity, price)
            else:
                result = await self._kis.sell_order(stock_code, quantity, price)
            trade = self._build_trade(
                strategy_type,
                stock_code,
                stock_name,
                side,
                quantity,
                record_price,
                ai_decision_id,
                status="filled" if result.is_success else "rejected",
                kis_order_no=result.order_no,
                error_message=result.message if not result.is_success else None,
                trading_mode=trading_mode,
            )

        self._db.add(trade)
        await self._db.commit()
        await self._db.refresh(trade)
        return trade

    def _build_trade(
        self,
        strategy_type: str,
        stock_code: str,
        stock_name: str,
        side: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None,
        status: str,
        kis_order_no: str = "",
        error_message: str | None = None,
        trading_mode: str = "mock",
    ) -> Trade:
        return Trade(
            stock_code=stock_code,
            stock_name=stock_name,
            side=side,
            order_type="market" if price == 0 else "limit",
            quantity=quantity,
            price=price,
            total_amount=price * quantity,
            status=status,
            strategy_type=strategy_type,
            ai_decision_id=ai_decision_id,
            kis_order_no=kis_order_no,
            error_message=error_message,
            executed_at=datetime.now(timezone.utc) if status != "rejected" else None,
            trading_mode=trading_mode,
        )
