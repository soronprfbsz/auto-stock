"""포트폴리오 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


class HoldingResponse(CamelModel):
    id: str
    stock_code: str
    stock_name: str
    strategy_type: str
    quantity: int
    average_buy_price: int
    total_invest_amount: int
    created_at: datetime
    updated_at: datetime


class BalanceItemResponse(CamelModel):
    stock_code: str
    stock_name: str
    quantity: int
    average_price: int
    current_price: int
    eval_amount: int
    profit_loss: int
    profit_rate: float


class TodayTradesSummaryResponse(CamelModel):
    buy_count: int = 0
    sell_count: int = 0
    buy_amount: int = 0
    sell_amount: int = 0
    total_count: int = 0


class BalanceResponse(CamelModel):
    initial_capital: int = 0
    deposit: int = 0
    purchase_amount: int = 0
    total_eval_amount: int = 0
    total_profit_loss: int = 0
    net_asset: int = 0
    items: list[BalanceItemResponse] = []
