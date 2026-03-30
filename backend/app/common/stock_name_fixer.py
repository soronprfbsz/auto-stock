"""서버 시작 시 종목명이 종목코드와 동일한 레코드를 WatchedStock 기준으로 보정한다."""

import structlog
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.api.stock.model import WatchedStock
from app.api.trade.model import Trade

logger = structlog.get_logger()


async def fix_stock_names(db: AsyncSession) -> None:
    """trade, holding 테이블에서 stock_name == stock_code인 행을 보정한다."""
    # WatchedStock에서 종목코드→종목명 매핑 로드
    result = await db.execute(select(WatchedStock.stock_code, WatchedStock.stock_name))
    name_map = {row.stock_code: row.stock_name for row in result.all()}

    if not name_map:
        return

    fixed_count = 0

    # Trade 테이블 보정
    for code, name in name_map.items():
        stmt = (
            update(Trade)
            .where(Trade.stock_code == code, Trade.stock_name == code)
            .values(stock_name=name)
        )
        r = await db.execute(stmt)
        fixed_count += r.rowcount

    # Holding 테이블 보정
    for code, name in name_map.items():
        stmt = (
            update(Holding)
            .where(Holding.stock_code == code, Holding.stock_name == code)
            .values(stock_name=name)
        )
        r = await db.execute(stmt)
        fixed_count += r.rowcount

    if fixed_count > 0:
        await db.commit()
        logger.info("종목명 보정 완료", fixed_count=fixed_count)
