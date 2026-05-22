"""매매 이력 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


class TradeResponse(CamelModel):
    id: str
    stock_code: str
    stock_name: str
    side: str
    order_type: str
    quantity: int
    price: int
    total_amount: int
    status: str
    strategy_type: str | None = None
    trade_reason: str | None = None
    ai_decision_id: str | None = None
    kis_order_no: str | None = None
    executed_at: datetime | None = None
    created_at: datetime
    # 매도 거래의 실현손익 (FIFO 전략별 매칭). 매수/미매칭 시 None.
    realized_profit: int | None = None
    realized_profit_rate: float | None = None


class TradeStatsResponse(CamelModel):
    total_trades: int = 0
    total_orders: int = 0
    win_count: int = 0
    loss_count: int = 0
    win_rate: float = 0.0
    total_profit: int = 0
    total_profit_rate: float = 0.0
    average_profit_rate: float = 0.0
    today_trades: int = 0
    today_orders: int = 0
    today_profit: int = 0
    today_profit_rate: float = 0.0


class DailyPnlResponse(CamelModel):
    date: str
    trades: int = 0
    profit: int = 0
    buy_count: int = 0
    sell_count: int = 0


class StockStatsResponse(CamelModel):
    stock_code: str
    stock_name: str
    strategy_type: str | None = None
    strategy_types: list[str] = []
    last_sell_at: datetime | None = None
    total_trades: int = 0
    total_orders: int = 0
    buy_count: int = 0
    sell_count: int = 0
    win_count: int = 0
    loss_count: int = 0
    win_rate: float = 0.0
    total_profit: int = 0
    profit_rate: float = 0.0
    avg_buy_price: int = 0
    avg_sell_price: int = 0
