"""포트폴리오 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


class HoldingResponse(CamelModel):
    id: str
    stock_code: str
    stock_name: str
    quantity: int
    average_buy_price: int
    total_invest_amount: int
    created_at: datetime
    updated_at: datetime


class BalanceResponse(CamelModel):
    total_eval_amount: int = 0
    total_profit_loss: int = 0
    deposit: int = 0
