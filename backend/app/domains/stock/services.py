"""감시 종목 비즈니스 로직"""

from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import StockAlreadyExistsError, StockNotFoundError
from app.domains.stock import master_loader
from app.domains.stock.models import PriceHistory, WatchedStock
from app.domains.stock.repositories import StockRepository
from app.domains.stock.schemas import (
    ChartPeriod,
    ChartPointResponse,
    StockCreateRequest,
    StockPriceResponse,
    StockSearchResult,
)
from app.external.kis.factory import create_kis_stock

# 기간별 일수 매핑
_PERIOD_DAYS: dict[ChartPeriod, int] = {
    ChartPeriod.ONE_WEEK: 7,
    ChartPeriod.ONE_MONTH: 30,
    ChartPeriod.ONE_YEAR: 365,
}


class StockService:
    @staticmethod
    async def search_stocks(query: str) -> list[StockSearchResult]:
        """종목명/코드로 검색 (KIS 마스터 파일 기반)"""
        results = await master_loader.search_stocks(query)
        return [StockSearchResult(stock_code=s["code"], stock_name=s["name"], market=s["market"]) for s in results]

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
        stock_code: str,
        redis_client: aioredis.Redis,
    ) -> StockPriceResponse:
        """KIS API를 통해 현재가 조회"""
        kis_stock = await create_kis_stock(redis_client)

        price = await kis_stock.get_price(stock_code)
        stock_name = price.stock_name
        if not stock_name:
            stock_name = await master_loader.get_stock_name(stock_code) or stock_code
        return StockPriceResponse(
            stock_code=price.stock_code,
            stock_name=stock_name,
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
        stock_code: str,
        period: ChartPeriod,
        redis_client: aioredis.Redis,
        db: AsyncSession | None = None,
        date: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[ChartPointResponse]:
        """KIS API를 통해 차트 데이터 조회"""
        kis_stock = await create_kis_stock(redis_client)

        # 기간 지정 일봉 (from/to 동시 지정)
        if date_from and date_to:
            start = date_from.replace("-", "")
            end = date_to.replace("-", "")
            try:
                daily = await kis_stock.get_daily_price_range(stock_code, start, end)
            except Exception:
                daily = []
            return [
                ChartPointResponse(datetime=_format_daily_date(d.date), price=d.close_price, volume=d.volume)
                for d in daily
            ]

        # 1일 + 과거 날짜 → 그날의 분봉
        if period == ChartPeriod.ONE_DAY and date:
            from app.common.market.timezone import KST as _KST

            today = datetime.now(_KST).strftime("%Y-%m-%d")
            if date < today:
                try:
                    minutes = await kis_stock.get_minutes_by_date(stock_code, date.replace("-", ""))
                except Exception:
                    minutes = []
                return [
                    ChartPointResponse(
                        datetime=_format_minute_time_for_date(m.time, date),
                        price=m.close_price,
                        volume=m.volume,
                    )
                    for m in minutes
                ]

        if period == ChartPeriod.ONE_DAY:
            # 당일 전체 1분봉: KIS API 반복 호출(30건씩)로 09:00~현재 전체 조회
            try:
                minutes = await kis_stock.get_today_full_minutes(stock_code)
                if minutes:
                    return [
                        ChartPointResponse(
                            datetime=_format_minute_time(m.time),
                            price=m.close_price,
                            volume=m.volume,
                        )
                        for m in minutes
                    ]
            except Exception:
                pass

            # 폴백: KIS 반복 조회 실패 시 DB 수집 데이터 사용
            if db:
                db_points = await _load_today_minute_bars(db, stock_code)
                if db_points:
                    return db_points

            return []

        # 일봉 데이터 (1w, 1m) / 주봉 데이터 (1y)
        # 1년치는 일봉 250+개 → KIS API 단일 호출 한계 회피 위해 주봉으로 집계.
        kis_period = "W" if period == ChartPeriod.ONE_YEAR else "D"
        daily_prices = await kis_stock.get_daily_price(stock_code, period=kis_period)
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
    """분봉 시간 포맷 변환 (HHMMSS -> ISO 8601 KST)

    KIS 분봉 시간은 이미 KST이므로 +09:00 오프셋을 붙입니다.
    """
    if len(time_str) < 6:
        return time_str
    from app.common.market.timezone import KST as _KST

    today = datetime.now(_KST).strftime("%Y-%m-%d")
    return f"{today}T{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}+09:00"


def _format_minute_time_for_date(time_str: str, date: str) -> str:
    """분봉 시간(HHMMSS)을 지정 날짜의 ISO 8601 KST 문자열로 변환."""
    if len(time_str) < 6:
        return time_str
    return f"{date}T{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}+09:00"


def _format_daily_date(date_str: str) -> str:
    """일봉 날짜 포맷 변환 (YYYYMMDD -> ISO 8601)"""
    if len(date_str) < 8:
        return date_str
    return f"{date_str[:4]}-{date_str[4:6]}-{date_str[6:8]}T00:00:00Z"


async def _load_today_minute_bars(db: AsyncSession, stock_code: str) -> list[ChartPointResponse]:
    """당일 장 시작 이후 저장된 틱 데이터를 1분 버킷으로 집계해 반환."""
    from app.common.market.timezone import KST as _KST

    now_kst = datetime.now(_KST)
    market_open = now_kst.replace(hour=9, minute=0, second=0, microsecond=0)
    market_open_utc = market_open.astimezone(timezone.utc)

    result = await db.execute(
        select(PriceHistory)
        .where(
            PriceHistory.stock_code == stock_code,
            PriceHistory.recorded_at >= market_open_utc,
        )
        .order_by(PriceHistory.recorded_at.asc())
    )
    rows = result.scalars().all()
    minute_bars: dict[str, ChartPointResponse] = {}
    for row in rows:
        recorded_kst = row.recorded_at.astimezone(_KST)
        minute_dt = recorded_kst.replace(second=0, microsecond=0)
        minute_key = minute_dt.isoformat()

        existing = minute_bars.get(minute_key)
        if existing is None:
            minute_bars[minute_key] = ChartPointResponse(
                datetime=minute_key,
                price=row.price,
                volume=row.volume,
            )
            continue

        # 같은 분에서는 최신 체결가를 종가처럼 유지하고 거래량은 누적한다.
        existing.price = row.price
        existing.volume += row.volume

    return list(minute_bars.values())
