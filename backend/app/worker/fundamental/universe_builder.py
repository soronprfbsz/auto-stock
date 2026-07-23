"""유니버스 빌더: DART corpCode + KIS 시총 랭킹 → fundamental_universe (1회성)."""

import asyncio

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.fundamental.repositories import FundamentalRepository
from app.domains.screener.filters.derivative_etf import DerivativeEtfFilter
from app.external.dart.fundamentals import DartFundamentalsClient
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.models import RankItem

logger = structlog.get_logger()

_derivative_filter = DerivativeEtfFilter()


def select_universe(corp_map: dict[str, str], caps: dict[str, int], top_n: int = 300) -> list[dict]:
    """corp_code 가 있고 시총이 있는 종목만, 시총 내림차순 상위 top_n."""
    rows = [
        {"stock_code": code, "corp_code": corp_map[code], "market": None, "name": None, "market_cap_oku": cap}
        for code, cap in caps.items()
        if code in corp_map and cap
    ]
    rows.sort(key=lambda r: r["market_cap_oku"], reverse=True)
    return rows[:top_n]


async def build_universe(
    dart: DartFundamentalsClient,
    kis: KisDomesticStock,
    session: AsyncSession,
    top_n: int = 300,
    concurrency: int = 10,
) -> int:
    """corpCode 로 상장사 목록 → 각 시총 조회(파생ETF 제외) → 상위 top_n 적재."""
    corp_map = await dart.fetch_corp_code_map()
    logger.info("corpCode 로드", listed=len(corp_map))

    sem = asyncio.Semaphore(concurrency)
    caps: dict[str, int] = {}

    async def _cap(code: str) -> None:
        async with sem:
            try:
                price = await kis.get_price(code)
                if not price.market_cap_oku:
                    return
                item = RankItem(
                    stock_code=price.stock_code or code,
                    stock_name=price.stock_name,
                    current_price=price.current_price,
                    change_rate=price.change_rate,
                    volume=price.volume,
                )
                if not _derivative_filter.passes(item):
                    logger.debug("파생ETF 제외", stock_code=code, stock_name=price.stock_name)
                    return
                caps[code] = int(price.market_cap_oku)
            except Exception as e:
                logger.debug("시총 조회 실패", stock_code=code, error=str(e))

    await asyncio.gather(*(_cap(code) for code in corp_map))
    entries = select_universe(corp_map, caps, top_n=top_n)

    repo = FundamentalRepository(session)
    inserted = await repo.upsert_universe(entries)
    await session.commit()
    logger.info("유니버스 적재", selected=len(entries), inserted=inserted)
    return inserted
