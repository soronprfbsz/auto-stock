"""감시 종목 비즈니스 로직"""

from datetime import datetime, timedelta, timezone

import httpx
import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exception import StockAlreadyExistsError, StockNotFoundError
from app.external.kis.auth import KisAuth
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.api.stock.model import WatchedStock
from app.api.stock.repository import StockRepository
from app.api.stock.schema import ChartPeriod, ChartPointResponse, StockCreateRequest, StockPriceResponse, StockSearchResult

logger = structlog.get_logger(__name__)

# 기간별 일수 매핑
_PERIOD_DAYS: dict[ChartPeriod, int] = {
    ChartPeriod.ONE_WEEK: 7,
    ChartPeriod.ONE_MONTH: 30,
    ChartPeriod.THREE_MONTHS: 90,
}


import io
import re
import zipfile

_KIS_MASTER_URLS = {
    "kospi": "https://new.real.download.dws.co.kr/common/master/kospi_code.mst.zip",
    "kosdaq": "https://new.real.download.dws.co.kr/common/master/kosdaq_code.mst.zip",
}

# 메모리 캐시: [{code, name, market}, ...]
_stock_master_cache: list[dict[str, str]] = []


async def _load_stock_master() -> list[dict[str, str]]:
    """KIS 마스터 파일에서 전 종목 리스트 로드 (메모리 캐시)"""
    global _stock_master_cache
    if _stock_master_cache:
        return _stock_master_cache

    results: list[dict[str, str]] = []
    async with httpx.AsyncClient(timeout=15) as client:
        for market, url in _KIS_MASTER_URLS.items():
            try:
                r = await client.get(url)
                r.raise_for_status()
                z = zipfile.ZipFile(io.BytesIO(r.content))
                data = z.read(z.namelist()[0]).decode("cp949", errors="replace")
                for line in data.strip().split("\n"):
                    short_code = line[:9].strip()
                    code = short_code[-6:] if len(short_code) >= 6 else short_code
                    if not (code.isdigit() and len(code) == 6):
                        continue
                    rest = line[21:]
                    match = re.match(r"^(.+?)\s{2,}", rest)
                    name = match.group(1).strip() if match else rest[:40].strip()
                    if name:
                        results.append({"code": code, "name": name, "market": market})
            except Exception:
                logger.warning("kis_master_download_failed", market=market)

    seen: set[str] = set()
    unique: list[dict[str, str]] = []
    for item in results:
        if item["code"] not in seen:
            seen.add(item["code"])
            unique.append(item)

    _stock_master_cache = unique
    logger.info("stock_master_loaded", count=len(unique))
    return unique


class StockService:
    @staticmethod
    async def search_stocks(query: str) -> list[StockSearchResult]:
        """종목명/코드로 검색 (KIS 마스터 파일 기반)"""
        master = await _load_stock_master()
        q = query.strip().upper()
        results = [
            StockSearchResult(stock_code=s["code"], stock_name=s["name"], market=s["market"])
            for s in master
            if q in s["name"].upper() or q in s["code"]
        ]
        return results[:15]

    def __init__(self, db: AsyncSession) -> None:
        self._repo = StockRepository(db)

    async def get_all(self) -> list[WatchedStock]:
        return await self._repo.find_all()

    async def create(self, request: StockCreateRequest) -> WatchedStock:
        # 중복 체크
        existing = await self._repo.find_by_code(request.stock_code)
        if existing:
            raise StockAlreadyExistsError()

        stock = WatchedStock(
            stock_code=request.stock_code,
            stock_name=request.stock_name,
            market=request.market,
        )
        return await self._repo.create(stock)

    async def delete(self, stock_code: str) -> None:
        is_deleted = await self._repo.delete_by_code(stock_code)
        if not is_deleted:
            raise StockNotFoundError()

    @staticmethod
    async def get_price(
        stock_code: str, redis_client: aioredis.Redis,
    ) -> StockPriceResponse:
        """KIS API를 통해 현재가 조회 (항상 실전 데이터)"""
        auth = KisAuth(redis_client=redis_client, mode="real")
        rest_client = KisRestClient(auth)
        kis_stock = KisDomesticStock(rest_client)

        price = await kis_stock.get_price(stock_code)
        return StockPriceResponse(
            stock_code=price.stock_code,
            stock_name=price.stock_name,
            current_price=price.current_price,
            change_price=price.change_price,
            change_rate=price.change_rate,
            volume=price.volume,
            open_price=price.open_price,
            high_price=price.high_price,
            low_price=price.low_price,
        )

    @staticmethod
    async def get_chart_data(
        stock_code: str, period: ChartPeriod, redis_client: aioredis.Redis,
    ) -> list[ChartPointResponse]:
        """KIS API를 통해 차트 데이터 조회 (항상 실전 데이터)"""
        auth = KisAuth(redis_client=redis_client, mode="real")
        rest_client = KisRestClient(auth)
        kis_stock = KisDomesticStock(rest_client)

        if period == ChartPeriod.ONE_DAY:
            # 분봉 데이터
            minutes = await kis_stock.get_minute_chart(stock_code)
            return [
                ChartPointResponse(
                    datetime=_format_minute_time(m.time),
                    price=m.close_price,
                    volume=m.volume,
                )
                for m in minutes
            ]

        # 일봉 데이터 (1w, 1m, 3m)
        daily_prices = await kis_stock.get_daily_price(stock_code)
        cutoff = datetime.now(timezone.utc) - timedelta(days=_PERIOD_DAYS[period])
        cutoff_str = cutoff.strftime("%Y%m%d")

        return [
            ChartPointResponse(
                datetime=_format_daily_date(d.date),
                price=d.close_price,
                volume=d.volume,
            )
            for d in daily_prices
            if d.date >= cutoff_str
        ]


def _format_minute_time(time_str: str) -> str:
    """분봉 시간 포맷 변환 (HHMMSS -> ISO 8601)

    오늘 날짜 + 시간을 KST 기준으로 조합한 뒤 UTC로 변환합니다.
    """
    if len(time_str) < 6:
        return time_str
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    return f"{today}T{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}Z"


def _format_daily_date(date_str: str) -> str:
    """일봉 날짜 포맷 변환 (YYYYMMDD -> ISO 8601)"""
    if len(date_str) < 8:
        return date_str
    return f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}T00:00:00Z"
