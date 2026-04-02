"""KIS 주문 직렬화 게이트웨이 — 종목별 잠금으로 동시 주문 충돌 방지"""

import asyncio
from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.api.trade.model import Trade
from app.common.telegram import notify_trade_complete
from app.config import settings
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()

_IS_DEV = settings.app_env == "development"


class SharedOrderGateway:
    """전략 간 공유 주문 게이트웨이

    - 동일 종목 주문은 asyncio.Lock으로 직렬화
    - 다른 종목 주문은 병렬 허용
    - strategy_type을 Trade 레코드에 기록
    """

    def __init__(self, kis_stock: KisDomesticStock, db: AsyncSession) -> None:
        self._kis = kis_stock
        self._db = db
        self._stock_locks: dict[str, asyncio.Lock] = {}

    def _get_lock(self, stock_code: str) -> asyncio.Lock:
        if stock_code not in self._stock_locks:
            self._stock_locks[stock_code] = asyncio.Lock()
        return self._stock_locks[stock_code]

    async def _get_stock_name(self, stock_code: str) -> str:
        from app.common.stock_resolver import resolve_stock_name
        return await resolve_stock_name(self._db, stock_code, self._kis)

    async def execute_buy(
        self,
        strategy_type: str,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
    ) -> Trade:
        async with self._get_lock(stock_code):
            record_price = estimated_price if estimated_price > 0 else price
            if not stock_name:
                stock_name = await self._get_stock_name(stock_code)

            # stock 테이블에 종목 등록
            from app.common.stock_resolver import ensure_stock_registered
            if stock_name and stock_name != stock_code:
                await ensure_stock_registered(self._db, stock_code, stock_name)

            if _IS_DEV:
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "buy",
                    quantity, record_price, ai_decision_id,
                    status="simulated", kis_order_no="DRY_RUN",
                )
            else:
                result = await self._kis.buy_order(stock_code, quantity, price)
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "buy",
                    quantity, record_price, ai_decision_id,
                    status="filled" if result.is_success else "rejected",
                    kis_order_no=result.order_no,
                    error_message=result.message if not result.is_success else None,
                )

            self._db.add(trade)
            await self._db.commit()
            await self._db.refresh(trade)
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
    ) -> Trade:
        async with self._get_lock(stock_code):
            record_price = estimated_price if estimated_price > 0 else price
            if not stock_name:
                stock_name = await self._get_stock_name(stock_code)

            holding = (await self._db.execute(
                select(Holding).where(
                    Holding.stock_code == stock_code,
                    Holding.strategy_type == strategy_type,
                )
            )).scalar_one_or_none()
            buy_avg = holding.average_buy_price if holding else record_price
            buy_qty = holding.quantity if holding else quantity

            if _IS_DEV:
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "sell",
                    quantity, record_price, ai_decision_id,
                    status="simulated", kis_order_no="DRY_RUN",
                )
            else:
                result = await self._kis.sell_order(stock_code, quantity, price)
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "sell",
                    quantity, record_price, ai_decision_id,
                    status="filled" if result.is_success else "rejected",
                    kis_order_no=result.order_no,
                    error_message=result.message if not result.is_success else None,
                )

            self._db.add(trade)
            await self._db.commit()
            await self._db.refresh(trade)

            if trade.status in ("filled", "simulated"):
                await notify_trade_complete(
                    stock_name, stock_code,
                    buy_price=buy_avg, buy_quantity=buy_qty,
                    sell_price=record_price, sell_quantity=quantity,
                )
            return trade

    def _build_trade(
        self,
        strategy_type: str, stock_code: str, stock_name: str,
        side: str, quantity: int, price: int,
        ai_decision_id: str | None,
        status: str, kis_order_no: str = "",
        error_message: str | None = None,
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
        )
