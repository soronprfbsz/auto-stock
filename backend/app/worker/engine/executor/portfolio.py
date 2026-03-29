"""포트폴리오 상태 관리"""

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding

logger = structlog.get_logger()


class PortfolioManager:
    """보유 종목 포트폴리오 관리"""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def update_after_buy(self, stock_code: str, stock_name: str, quantity: int, price: int) -> None:
        """매수 후 보유 종목 업데이트"""
        result = await self._db.execute(select(Holding).where(Holding.stock_code == stock_code))
        holding = result.scalar_one_or_none()

        if holding:
            # 기존 보유: 평균 단가 재계산
            total_qty = holding.quantity + quantity
            total_amount = holding.total_invest_amount + (price * quantity)
            holding.quantity = total_qty
            holding.average_buy_price = total_amount // total_qty
            holding.total_invest_amount = total_amount
        else:
            # 신규 매수
            holding = Holding(
                stock_code=stock_code,
                stock_name=stock_name,
                quantity=quantity,
                average_buy_price=price,
                total_invest_amount=price * quantity,
            )
            self._db.add(holding)

        await self._db.commit()
        logger.info("포트폴리오 매수 반영", stock_code=stock_code, quantity=quantity)

    async def update_after_sell(self, stock_code: str, quantity: int, price: int) -> None:
        """매도 후 보유 종목 업데이트"""
        result = await self._db.execute(select(Holding).where(Holding.stock_code == stock_code))
        holding = result.scalar_one_or_none()

        if not holding:
            logger.warning("매도했으나 보유 종목 없음", stock_code=stock_code)
            return

        holding.quantity -= quantity
        holding.total_invest_amount -= holding.average_buy_price * quantity

        if holding.quantity <= 0:
            await self._db.delete(holding)
        await self._db.commit()
        logger.info("포트폴리오 매도 반영", stock_code=stock_code, remaining=max(0, holding.quantity))

    async def get_holding(self, stock_code: str) -> Holding | None:
        """종목별 보유 정보 조회"""
        result = await self._db.execute(select(Holding).where(Holding.stock_code == stock_code))
        return result.scalar_one_or_none()

    async def get_holdings_count(self) -> int:
        """현재 보유 종목 수 조회"""
        result = await self._db.execute(select(func.count()).select_from(Holding))
        return result.scalar() or 0

    async def get_total_asset(self) -> int:
        """총 투자 금액 조회"""
        result = await self._db.execute(select(Holding))
        holdings = result.scalars().all()
        return sum(h.total_invest_amount for h in holdings)
