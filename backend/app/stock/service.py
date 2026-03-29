"""감시 종목 비즈니스 로직"""

from datetime import datetime, timedelta, timezone

import httpx
import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exception import StockAlreadyExistsError, StockNotFoundError
from app.kis_client.auth import KisAuth
from app.kis_client.domestic_stock import KisDomesticStock
from app.kis_client.rest_client import KisRestClient
from app.stock.model import WatchedStock
from app.stock.repository import StockRepository
from app.stock.schema import ChartPeriod, ChartPointResponse, StockCreateRequest, StockPriceResponse, StockSearchResult

logger = structlog.get_logger(__name__)

# 기간별 일수 매핑
_PERIOD_DAYS: dict[ChartPeriod, int] = {
    ChartPeriod.ONE_WEEK: 7,
    ChartPeriod.ONE_MONTH: 30,
    ChartPeriod.THREE_MONTHS: 90,
}


_NAVER_AC_URL = "https://ac.finance.naver.com/ac"


class StockService:
    @staticmethod
    async def search_stocks(query: str) -> list[StockSearchResult]:
        """네이버 금융 자동완성 API로 종목 검색"""
        try:
            async with httpx.AsyncClient(timeout=5) as client:
                r = await client.get(_NAVER_AC_URL, params={
                    "q": query, "q_enc": "utf-8", "st": "111", "frm": "stock",
                    "r_format": "json", "r_enc": "utf-8", "r_unicode": "0",
                    "t_koreng": "1", "r_lt": "111",
                })
                r.raise_for_status()
                data = r.json()
                raw_items = data.get("items", [[]])[0]
                results = []
                for item in raw_items[:10]:
                    name = item[0][0] if item[0] else ""
                    code = item[1][0] if item[1] else ""
                    if code and name:
                        results.append(StockSearchResult(stock_code=code, stock_name=name))
                return results
        except Exception:
            logger.warning("naver_stock_search_failed", query=query)
            return []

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
