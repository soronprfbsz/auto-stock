"""펀더멘털 데이터 레이어 1회성 백필 오케스트레이터.

유니버스 빌드 → 재무·배당 백필 → 월봉 가격 백필 순으로 실행한다.
멱등(upsert)이라 반복 실행 안전.

실행: docker exec auto-stock-trading python -m app.worker.fundamental.backfill
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select

import app.bootstrap  # noqa: F401  (KST 타임스탬프 로깅)
from app.common.database import async_session_factory, engine
from app.config import settings
from app.domains.fundamental.models import FundamentalUniverse
from app.external.dart.fundamentals import DartFundamentalsClient
from app.external.kis.factory import create_kis_stock
from app.worker.fundamental.financials_backfill import backfill_universe
from app.worker.fundamental.price_backfill import backfill_prices
from app.worker.fundamental.universe_builder import build_universe

logger = structlog.get_logger()


async def main(top_n: int = 300, start_year: int = 2015) -> None:
    now = datetime.now(timezone.utc)
    end_date = now.strftime("%Y%m%d")
    start_date = f"{start_year}0101"
    years = [str(y) for y in range(start_year, now.year + 1)]

    redis_client = aioredis.from_url(settings.redis_url)
    try:
        dart = DartFundamentalsClient()
        kis = await create_kis_stock(redis_client)

        async with async_session_factory() as session:
            logger.info("① 유니버스 빌드 시작", top_n=top_n)
            await build_universe(dart, kis, session, top_n=top_n)

            universe = [
                {"stock_code": row.stock_code, "corp_code": row.corp_code}
                for row in (
                    await session.execute(select(FundamentalUniverse).where(FundamentalUniverse.is_active))
                ).scalars()
            ]
            logger.info("② 재무·배당 백필 시작", universe=len(universe), years=years)
            completed = await backfill_universe(dart, session, universe, years)

            if completed:
                logger.info("③ 월봉 가격 백필 시작", start=start_date, end=end_date)
                await backfill_prices(kis, session, universe, start_date, end_date)

        if completed:
            logger.info("백필 완료", universe=len(universe))
        else:
            logger.error("백필 중단 — DART 한도 초과", universe=len(universe))
    finally:
        await redis_client.aclose()
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
