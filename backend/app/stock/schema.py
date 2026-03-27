"""감시 종목 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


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
