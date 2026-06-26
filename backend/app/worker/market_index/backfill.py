"""시장 지수 일별 OHLC 백필 (일회성). US=FRED, KR=KIS.

레짐 분석(전일 미국장→익일 국장) 백테스트를 위해 US/KR 지수 2년치를 적재한다.
멱등(upsert)이라 반복 실행 안전. 운영 컨테이너에서:

    docker exec -w /app auto-stock-api python -m app.worker.market_index.backfill --years 2

FRED_API_KEY 환경변수 필요(US 지수). KR은 KIS 인증(redis)로 처리.
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import timedelta

import redis.asyncio as aioredis
import structlog

import app.bootstrap  # noqa: F401  (KST 타임스탬프 로깅)
from app.common.database import async_session_factory, engine
from app.common.market.timezone import now_kst
from app.config import settings
from app.domains.market_index.services import ALL_INDEX_CODES, MarketIndexService
from app.external.fred.client import FredClient
from app.external.kis.factory import create_kis_stock

logger = structlog.get_logger()


async def _run(years: float, codes: list[str]) -> None:
    now = now_kst()
    start = (now - timedelta(days=int(years * 365))).strftime("%Y%m%d")
    end = now.strftime("%Y%m%d")
    logger.info("시장지수 백필 시작", start=start, end=end, codes=codes)
    redis_client = aioredis.from_url(settings.redis_url)
    try:
        kis_stock = await create_kis_stock(redis_client)
        fred = FredClient(settings.fred_api_key)
        async with async_session_factory() as db:
            svc = MarketIndexService(db, fred_client=fred, kis_stock=kis_stock)
            res = await svc.ingest(codes, start, end)
            await db.commit()
        logger.info("시장지수 백필 완료", start=start, end=end, **res)
        print(f"백필 {start}~{end}: {res}")
    finally:
        await redis_client.aclose()
        await engine.dispose()


def main() -> None:
    ap = argparse.ArgumentParser(description="시장 지수 일별 OHLC 백필 (FRED/KIS)")
    ap.add_argument("--years", type=float, default=2.0, help="백필 연수 (기본 2)")
    ap.add_argument(
        "--codes",
        nargs="*",
        default=ALL_INDEX_CODES,
        help=f"적재할 지수 코드 (기본 전체: {ALL_INDEX_CODES})",
    )
    args = ap.parse_args()
    asyncio.run(_run(args.years, args.codes))


if __name__ == "__main__":
    main()
