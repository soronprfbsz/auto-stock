"""포트폴리오 상태 관리"""

import structlog
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.external.kis.domestic_stock import KisDomesticStock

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

    async def sync_with_kis(self, kis_stock: KisDomesticStock) -> None:
        """KIS 실제 잔고와 DB 보유 종목을 동기화.

        멀티전략 환경에서 다른 전략이 보유한 종목은 건너뛴다.
        KIS 계좌 잔고는 전략 구분이 없으므로, DB에 이미 다른 전략으로
        등록된 종목은 현재 전략에 중복 추가하지 않는다.
        """
        balance = await kis_stock.get_balance()
        kis_map = {item.stock_code: item for item in balance.items}
        db_holdings = await self.get_holdings()
        db_map = {h.stock_code: h for h in db_holdings}

        # 다른 전략이 보유 중인 종목 코드 수집 (중복 등록 방지)
        other_strategy_codes: set[str] = set()
        all_holdings = (await self._db.execute(
            select(Holding).where(Holding.strategy_type != self._strategy_type)
        )).scalars().all()
        for h in all_holdings:
            other_strategy_codes.add(h.stock_code)

        # DB에만 있고 KIS에 없는 종목 → 삭제
        for code, holding in db_map.items():
            if code not in kis_map:
                await self._db.delete(holding)
                logger.warning("잔고 동기화: DB 보유 종목 삭제 (KIS 잔고 없음)", stock_code=code)

        # KIS에만 있고 DB에 없는 종목 → 추가 (단, 다른 전략 보유 종목 제외)
        for code, item in kis_map.items():
            if code not in db_map:
                if code in other_strategy_codes:
                    logger.info(
                        "잔고 동기화: 다른 전략 보유 종목 스킵",
                        stock_code=code, strategy=self._strategy_type,
                    )
                    continue
                self._db.add(Holding(
                    stock_code=item.stock_code,
                    stock_name=item.stock_name,
                    strategy_type=self._strategy_type,
                    quantity=item.quantity,
                    average_buy_price=item.average_price,
                    total_invest_amount=item.average_price * item.quantity,
                ))
                logger.warning("잔고 동기화: KIS 잔고 추가", stock_code=code, quantity=item.quantity)

        # 양쪽 다 있지만 수량이 다른 종목 → KIS 기준으로 보정
        for code in db_map.keys() & kis_map.keys():
            holding = db_map[code]
            kis_item = kis_map[code]
            if holding.quantity != kis_item.quantity:
                logger.warning(
                    "잔고 동기화: 수량 보정",
                    stock_code=code,
                    db_qty=holding.quantity,
                    kis_qty=kis_item.quantity,
                )
                holding.quantity = kis_item.quantity
                holding.average_buy_price = kis_item.average_price
                holding.total_invest_amount = kis_item.average_price * kis_item.quantity

        await self._db.commit()
        logger.info("잔고 동기화 완료", db_only=len(db_map.keys() - kis_map.keys()), kis_only=len(kis_map.keys() - db_map.keys()))

    async def get_cross_strategy_holdings(self) -> dict[str, int]:
        """전 전략 합산 보유 금액 (종목코드 → 투자금액)"""
        result = await self._db.execute(select(Holding))
        all_holdings = list(result.scalars().all())
        totals: dict[str, int] = {}
        for h in all_holdings:
            totals[h.stock_code] = totals.get(h.stock_code, 0) + h.total_invest_amount
        return totals
