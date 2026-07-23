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

# 조회 성공률이 이보다 낮으면 "시총 상위 N"이 부분 표본에서 뽑힌 왜곡된 앵커가 된다.
MIN_LOOKUP_SUCCESS_RATE = 0.5


def select_universe(
    corp_map: dict[str, str],
    caps: dict[str, int],
    top_n: int = 300,
    names: dict[str, str] | None = None,
) -> list[dict]:
    """corp_code 가 있고 시총이 있는 종목만, 시총 내림차순 상위 top_n."""
    names = names or {}
    rows = [
        {
            "stock_code": code,
            "corp_code": corp_map[code],
            "market": None,
            "name": names.get(code) or None,
            "market_cap_oku": cap,
        }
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
    """corpCode 로 상장사 목록 → 각 시총 조회(파생ETF 제외) → 상위 top_n 적재.

    유니버스는 이후 모든 백필·백테스트의 앵커라 부분 실패로 왜곡된 채 적재되면 안 된다.
    조회 성공률이 MIN_LOOKUP_SUCCESS_RATE 미만이면 아무것도 쓰지 않고 중단한다.
    """
    corp_map = await dart.fetch_corp_code_map()
    logger.info("corpCode 로드", listed=len(corp_map))
    if not corp_map:
        logger.error("corpCode 가 비어 유니버스를 만들 수 없음 — 중단")
        return 0

    sem = asyncio.Semaphore(concurrency)
    caps: dict[str, int] = {}
    names: dict[str, str] = {}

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
                # 주의: 실전 모드의 get_price 는 hts_kor_isnm 을 빈값으로 준다(domestic_stock.py 참고).
                # 즉 이름 기반 파생ETF 제외는 사실상 무력하고, 실질 가드는 corp_map(DART 상장사) 소속이다.
                if not _derivative_filter.passes(item):
                    logger.debug("파생ETF 제외", stock_code=code, stock_name=price.stock_name)
                    return
                caps[code] = int(price.market_cap_oku)
                if price.stock_name:
                    names[code] = price.stock_name
            except Exception as e:
                logger.debug("시총 조회 실패", stock_code=code, error=str(e))

    await asyncio.gather(*(_cap(code) for code in corp_map))

    success_rate = len(caps) / len(corp_map)
    logger.info("유니버스 시총 조회 성공률", looked_up=len(caps), listed=len(corp_map), success_rate=success_rate)
    if success_rate < MIN_LOOKUP_SUCCESS_RATE:
        logger.error(
            "유니버스 시총 조회 성공률 미달 — 중단",
            success_rate=success_rate,
            threshold=MIN_LOOKUP_SUCCESS_RATE,
            looked_up=len(caps),
            listed=len(corp_map),
        )
        return 0

    entries = select_universe(corp_map, caps, top_n=top_n, names=names)

    repo = FundamentalRepository(session)
    inserted = await repo.upsert_universe(entries)
    await session.commit()
    logger.info("유니버스 적재", selected=len(entries), inserted=inserted)
    return inserted
