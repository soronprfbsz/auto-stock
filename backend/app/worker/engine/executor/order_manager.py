"""주문 실행 관리"""

from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.telegram import notify_trade_complete
from app.config import settings
from app.external.kis.domestic_stock import KisDomesticStock
from app.api.portfolio.model import Holding
from app.api.stock.model import WatchedStock
from app.api.trade.model import Trade

logger = structlog.get_logger()

_IS_DEV = settings.app_env == "development"


class OrderManager:
    """주문 실행 + DB 기록"""

    def __init__(self, kis_stock: KisDomesticStock, db: AsyncSession, strategy_type: str = "swing") -> None:
        self._kis = kis_stock
        self._db = db
        self._strategy_type = strategy_type

    async def _get_stock_name(self, stock_code: str) -> str:
        """종목명 조회: watched_stock → KIS API → stock_code 폴백"""
        # 1) DB 감시 종목에서 조회
        result = (await self._db.execute(
            select(WatchedStock.stock_name).where(WatchedStock.stock_code == stock_code)
        )).scalar_one_or_none()
        if result:
            return result

        # 2) KIS API에서 조회
        try:
            price = await self._kis.get_price(stock_code)
            if price.stock_name:
                return price.stock_name
        except Exception:
            logger.warning("종목명 KIS 조회 실패", stock_code=stock_code)

        # 3) 최후 폴백 (발생하면 안 됨)
        logger.warning("종목명 확인 불가 — stock_code를 대체 사용", stock_code=stock_code)
        return stock_code

    async def execute_buy(
        self,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
    ) -> Trade:
        """매수 주문 실행 및 DB 기록"""
        record_price = estimated_price if estimated_price > 0 else price
        if not stock_name:
            stock_name = await self._get_stock_name(stock_code)

        if _IS_DEV:
            logger.info("매수 주문 [DRY RUN]", stock_code=stock_code, quantity=quantity, price=record_price)
            trade = self._build_trade(
                stock_code, stock_name, "buy", quantity, record_price, ai_decision_id,
                status="simulated", kis_order_no="DRY_RUN",
            )
        else:
            logger.info("매수 주문 실행", stock_code=stock_code, quantity=quantity, price=price)
            result = await self._kis.buy_order(stock_code, quantity, price)
            trade = self._build_trade(
                stock_code, stock_name, "buy", quantity, record_price, ai_decision_id,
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
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
    ) -> Trade:
        """매도 주문 실행 및 DB 기록"""
        record_price = estimated_price if estimated_price > 0 else price
        if not stock_name:
            stock_name = await self._get_stock_name(stock_code)

        # 매도 전에 평균 매수가를 조회 (매도 후에는 holding이 삭제될 수 있음)
        holding = (await self._db.execute(
            select(Holding).where(
                Holding.stock_code == stock_code,
                Holding.strategy_type == self._strategy_type,
            )
        )).scalar_one_or_none()
        buy_avg = holding.average_buy_price if holding else record_price
        buy_qty = holding.quantity if holding else quantity

        if _IS_DEV:
            logger.info("매도 주문 [DRY RUN]", stock_code=stock_code, quantity=quantity, price=record_price)
            trade = self._build_trade(
                stock_code, stock_name, "sell", quantity, record_price, ai_decision_id,
                status="simulated", kis_order_no="DRY_RUN",
            )
        else:
            logger.info("매도 주문 실행", stock_code=stock_code, quantity=quantity, price=price)
            result = await self._kis.sell_order(stock_code, quantity, price)
            trade = self._build_trade(
                stock_code, stock_name, "sell", quantity, record_price, ai_decision_id,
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
                buy_price=buy_avg,
                buy_quantity=buy_qty,
                sell_price=record_price,
                sell_quantity=quantity,
            )

        return trade

    def _build_trade(
        self,
        stock_code: str, stock_name: str, side: str,
        quantity: int, price: int, ai_decision_id: str | None,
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
            strategy_type=self._strategy_type,
            ai_decision_id=ai_decision_id,
            kis_order_no=kis_order_no,
            error_message=error_message,
            executed_at=datetime.now(timezone.utc) if status != "rejected" else None,
        )
