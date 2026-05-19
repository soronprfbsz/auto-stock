"""감시 종목 Pydantic 스키마"""

from datetime import datetime
from enum import Enum

from app.common.schema import CamelModel


class ChartPeriod(str, Enum):
    """차트 기간"""

    ONE_DAY = "1d"
    ONE_WEEK = "1w"
    ONE_MONTH = "1m"
    ONE_YEAR = "1y"
    CUSTOM = "custom"


class StockSearchResult(CamelModel):
    """종목 검색 결과"""

    stock_code: str
    stock_name: str
    market: str = ""


class StockCreateRequest(CamelModel):
    """종목 등록 요청"""

    stock_code: str
    stock_name: str
    market: str = "kospi"


class StockResponse(CamelModel):
    """종목 응답"""

    id: str
    stock_code: str
    stock_name: str
    market: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class StockPriceResponse(CamelModel):
    """종목 현재가 응답"""

    stock_code: str
    stock_name: str
    current_price: int
    change_price: int
    change_rate: float
    volume: int
    open_price: int
    high_price: int
    low_price: int


class ChartPointResponse(CamelModel):
    """차트 데이터 포인트 응답"""

    datetime: str
    price: int
    volume: int
