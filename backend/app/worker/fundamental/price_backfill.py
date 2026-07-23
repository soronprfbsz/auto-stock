"""KIS 월봉 가격 백필 워커 (1회성, 멱등)."""

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.fundamental.repositories import FundamentalRepository

logger = structlog.get_logger()


async def backfill_prices(
    kis,
    session: AsyncSession,
    universe: list[dict],
    start_date: str,
    end_date: str,
) -> int:
    """유니버스 전 종목 월봉 백필. 종목별로 성공 시 커밋, 실패 시 롤백 후 경고 로그만 남기고 계속한다.

    롤백 없이 넘어가면 flush 실패로 세션 트랜잭션이 오염돼 이후 모든 종목이 연쇄 실패한다.
    """
    repo = FundamentalRepository(session)
    total = 0
    for entry in universe:
        code = entry["stock_code"]
        try:
            bars = await kis.get_monthly_prices(code, start_date, end_date)
            total += await repo.upsert_monthly_prices(code, bars)
            await session.commit()
        except Exception as e:
            await session.rollback()
            logger.warning("월봉 백필 실패", stock_code=code, error=str(e))
    logger.info("월봉 백필 완료", rows=total, universe_size=len(universe))
    return total
