"""포트폴리오 상태 관리"""

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding

logger = structlog.get_logger()


class PortfolioManager:
    """보유 종목 포트폴리오 관리"""

    def __init__(self, db: AsyncSession, strategy_type: str = "swing") -> None:
        self._db = db
        self._strategy_type = strategy_type

    def _my_holdings_query(self):
        """현재 전략의 보유 종목 쿼리"""
        return select(Holding).where(Holding.strategy_type == self._strategy_type)

    async def update_after_buy(self, stock_code: str, stock_name: str, quantity: int, price: int) -> None:
        """매수 후 보유 종목 업데이트"""
        result = await self._db.execute(
            self._my_holdings_query().where(Holding.stock_code == stock_code)
        )
        holding = result.scalar_one_or_none()

        if holding:
            total_qty = holding.quantity + quantity
            total_amount = holding.total_invest_amount + (price * quantity)
            holding.quantity = total_qty
            holding.average_buy_price = total_amount // total_qty
            holding.total_invest_amount = total_amount
        else:
            holding = Holding(
                stock_code=stock_code,
                stock_name=stock_name,
                strategy_type=self._strategy_type,
                quantity=quantity,
                average_buy_price=price,
                total_invest_amount=price * quantity,
            )
            self._db.add(holding)

        await self._db.commit()
        logger.info("포트폴리오 매수 반영", stock_code=stock_code, strategy=self._strategy_type, quantity=quantity)

    async def update_after_sell(self, stock_code: str, quantity: int, price: int) -> None:
        """매도 후 보유 종목 업데이트"""
        result = await self._db.execute(
            self._my_holdings_query().where(Holding.stock_code == stock_code)
        )
        holding = result.scalar_one_or_none()

        if not holding:
            logger.warning("매도했으나 보유 종목 없음", stock_code=stock_code, strategy=self._strategy_type)
            return

        holding.quantity -= quantity
        holding.total_invest_amount -= holding.average_buy_price * quantity

        if holding.quantity <= 0:
            await self._db.delete(holding)
        await self._db.commit()
        logger.info("포트폴리오 매도 반영", stock_code=stock_code, remaining=max(0, holding.quantity))

    async def get_holding(self, stock_code: str) -> Holding | None:
        """종목별 보유 정보 조회 (현재 전략)"""
        result = await self._db.execute(
            self._my_holdings_query().where(Holding.stock_code == stock_code)
        )
        return result.scalar_one_or_none()

    async def get_holdings(self) -> list[Holding]:
        """현재 전략의 보유 종목 목록"""
        result = await self._db.execute(self._my_holdings_query())
        return list(result.scalars().all())

    async def get_holdings_count(self) -> int:
        """현재 전략의 보유 종목 수"""
        result = await self._db.execute(
            select(func.count()).select_from(Holding).where(
                Holding.strategy_type == self._strategy_type,
            )
        )
        return result.scalar() or 0

    async def get_total_asset(self) -> int:
        """현재 전략의 총 투자 금액"""
        holdings = await self.get_holdings()
        return sum(h.total_invest_amount for h in holdings)

    async def get_cross_strategy_holdings(self) -> dict[str, int]:
        """전 전략 합산 보유 금액 (종목코드 → 투자금액)"""
        result = await self._db.execute(select(Holding))
        all_holdings = list(result.scalars().all())
        totals: dict[str, int] = {}
        for h in all_holdings:
            totals[h.stock_code] = totals.get(h.stock_code, 0) + h.total_invest_amount
        return totals
