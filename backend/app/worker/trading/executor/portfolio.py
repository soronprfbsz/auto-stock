"""포트폴리오 상태 관리 — Holding은 전략 매핑 + 임시 상태, KIS가 source of truth"""

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.stock.code import normalize_stock_code
from app.domains.portfolio.models import Holding

logger = structlog.get_logger()


class PortfolioManager:
    """보유 종목 포트폴리오 관리

    Holding 테이블은 전략 매핑(stock_code↔strategy_type)과
    엔진의 즉각적 판단을 위한 임시 상태. 60초마다 KIS 동기화가 정확한 값으로 보정.
    """

    def __init__(self, db: AsyncSession, strategy_type: str = "swing", trading_mode: str = "mock") -> None:
        self._db = db
        self._strategy_type = strategy_type
        self._trading_mode = trading_mode

    def _my_holdings_query(self):
        return select(Holding).where(
            Holding.strategy_type == self._strategy_type,
            Holding.trading_mode == self._trading_mode,
        )

    async def update_after_buy(self, stock_code: str, stock_name: str, quantity: int, price: int) -> None:
        """매수 후 holding 등록/갱신 — KIS sync가 정확한 값으로 보정"""
        if quantity <= 0:
            logger.warning(
                "체결 수량 0 — Holding 생성 건너뜀 (체결 미확인)",
                stock_code=stock_code,
                strategy=self._strategy_type,
            )
            return
        normalized_code = normalize_stock_code(stock_code)
        result = await self._db.execute(self._my_holdings_query().where(Holding.stock_code == normalized_code))
        holding = result.scalar_one_or_none()

        if holding:
            total_quantity = holding.quantity + quantity
            if total_quantity > 0:
                holding.average_buy_price = int(
                    ((holding.quantity * holding.average_buy_price) + (quantity * price)) / total_quantity
                )
            holding.quantity += quantity
        else:
            self._db.add(
                Holding(
                    stock_code=normalized_code,
                    stock_name=stock_name,
                    strategy_type=self._strategy_type,
                    quantity=quantity,
                    average_buy_price=price,
                    trading_mode=self._trading_mode,
                )
            )

        await self._db.commit()
        logger.info("포트폴리오 매수 반영", stock_code=normalized_code, strategy=self._strategy_type, quantity=quantity)

    async def update_after_sell(self, stock_code: str, quantity: int, price: int) -> None:
        """매도 후 holding 갱신/삭제 — KIS sync가 보정"""
        normalized_code = normalize_stock_code(stock_code)
        result = await self._db.execute(self._my_holdings_query().where(Holding.stock_code == normalized_code))
        holding = result.scalar_one_or_none()

        if not holding:
            logger.warning("매도했으나 보유 종목 없음", stock_code=normalized_code, strategy=self._strategy_type)
            return

        holding.quantity -= quantity
        if holding.quantity <= 0:
            await self._db.delete(holding)
        await self._db.commit()
        logger.info("포트폴리오 매도 반영", stock_code=normalized_code, remaining=max(0, holding.quantity))

    async def get_holding(self, stock_code: str) -> Holding | None:
        normalized_code = normalize_stock_code(stock_code)
        result = await self._db.execute(self._my_holdings_query().where(Holding.stock_code == normalized_code))
        return result.scalar_one_or_none()

    async def get_holdings(self) -> list[Holding]:
        result = await self._db.execute(self._my_holdings_query())
        return list(result.scalars().all())

    async def get_holdings_count(self) -> int:
        result = await self._db.execute(
            select(func.count())
            .select_from(Holding)
            .where(
                Holding.strategy_type == self._strategy_type,
                Holding.trading_mode == self._trading_mode,
            )
        )
        return result.scalar() or 0

    async def get_total_asset(self) -> int:
        """현재 전략의 총 투자 금액 (quantity × average_buy_price)"""
        holdings = await self.get_holdings()
        return sum(h.quantity * h.average_buy_price for h in holdings)

    async def get_cross_strategy_holdings(self) -> dict[str, int]:
        """전 전략 합산 보유 금액 (종목코드 → 투자금액)"""
        result = await self._db.execute(select(Holding).where(Holding.trading_mode == self._trading_mode))
        totals: dict[str, int] = {}
        for h in result.scalars().all():
            totals[h.stock_code] = totals.get(h.stock_code, 0) + h.quantity * h.average_buy_price
        return totals
