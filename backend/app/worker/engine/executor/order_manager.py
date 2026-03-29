"""주문 실행 관리"""

from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from sqlalchemy import select

from app.common.telegram import notify_buy, notify_sell
from app.external.kis.domestic_stock import KisDomesticStock
from app.api.portfolio.model import Holding
from app.api.trade.model import Trade

logger = structlog.get_logger()


class OrderManager:
    """주문 실행 + DB 기록"""

    def __init__(self, kis_stock: KisDomesticStock, db: AsyncSession) -> None:
        self._kis = kis_stock
        self._db = db

    async def execute_buy(
        self,
        stock_code: str,
        stock_name: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
    ) -> Trade:
        """매수 주문 실행 및 DB 기록"""
        logger.info("매수 주문 실행", stock_code=stock_code, quantity=quantity, price=price)

        # KIS API 주문
        result = await self._kis.buy_order(stock_code, quantity, price)

        # 시장가 주문(price=0)의 경우 추정가로 금액 기록
        record_price = estimated_price if estimated_price > 0 else price

        # DB 기록
        trade = Trade(
            stock_code=stock_code,
            stock_name=stock_name,
            side="buy",
            order_type="market" if price == 0 else "limit",
            quantity=quantity,
            price=record_price,
            total_amount=record_price * quantity,
            status="filled" if result.is_success else "rejected",
            ai_decision_id=ai_decision_id,
            kis_order_no=result.order_no,
            error_message=result.message if not result.is_success else None,
            executed_at=datetime.now(timezone.utc) if result.is_success else None,
        )
        self._db.add(trade)
        await self._db.commit()
        await self._db.refresh(trade)

        logger.info("매수 주문 완료", trade_id=trade.id, is_success=result.is_success)

        if result.is_success:
            await notify_buy(stock_name, stock_code, quantity, record_price, trade.total_amount)

        return trade

    async def execute_sell(
        self,
        stock_code: str,
        stock_name: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
    ) -> Trade:
        """매도 주문 실행 및 DB 기록"""
        logger.info("매도 주문 실행", stock_code=stock_code, quantity=quantity, price=price)

        result = await self._kis.sell_order(stock_code, quantity, price)

        # 시장가 주문(price=0)의 경우 추정가로 금액 기록
        record_price = estimated_price if estimated_price > 0 else price

        trade = Trade(
            stock_code=stock_code,
            stock_name=stock_name,
            side="sell",
            order_type="market" if price == 0 else "limit",
            quantity=quantity,
            price=record_price,
            total_amount=record_price * quantity,
            status="filled" if result.is_success else "rejected",
            ai_decision_id=ai_decision_id,
            kis_order_no=result.order_no,
            error_message=result.message if not result.is_success else None,
            executed_at=datetime.now(timezone.utc) if result.is_success else None,
        )
        self._db.add(trade)
        await self._db.commit()
        await self._db.refresh(trade)

        logger.info("매도 주문 완료", trade_id=trade.id, is_success=result.is_success)

        if result.is_success:
            # Holding에서 매수 평균가 조회
            holding = (await self._db.execute(
                select(Holding).where(Holding.stock_code == stock_code)
            )).scalar_one_or_none()
            buy_avg = holding.average_buy_price if holding else record_price

            await notify_sell(stock_name, stock_code, quantity, record_price, buy_avg, trade.total_amount)

        return trade
