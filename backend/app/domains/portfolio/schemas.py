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
    created_at: datetime
    updated_at: datetime


class BalanceItemResponse(CamelModel):
    stock_code: str
    stock_name: str
    strategy_type: str | None = None
    quantity: int
    average_price: int
    current_price: int
    eval_amount: int
    profit_loss: int
    profit_rate: float


class HoldingDetailResponse(CamelModel):
    """보유종목 상세 — KIS 잔고 + 공시/청산 조건"""

    stock_code: str
    stock_name: str
    strategy_type: str | None = None
    trade_reason: str | None = None
    quantity: int
    average_price: int
    current_price: int
    eval_amount: int
    profit_loss: int
    profit_rate: float
    # 청산 조건
    days_held: int = 0
    exit_due_at: str | None = None
    # 공시 정보
    event_type: str | None = None
    report_nm: str | None = None
    ai_score: float | None = None
    entered_at: str | None = None


class TodayTradesSummaryResponse(CamelModel):
    buy_count: int = 0
    sell_count: int = 0
    buy_amount: int = 0
    sell_amount: int = 0
    total_count: int = 0
    realized_profit: int = 0
    realized_profit_rate: float = 0.0


class ExecutionResponse(CamelModel):
    """KIS 체결 내역 + DB 전략 정보"""

    order_no: str
    stock_code: str
    stock_name: str
    strategy_type: str | None = None
    trade_reason: str | None = None
    side: str
    quantity: int
    price: int
    total_amount: int
    executed_at: str  # ISO 8601 datetime (UTC) — 프론트에서 KST 변환
    # 매도 거래의 실현손익 (FIFO 전략별 매칭). 매수/미매칭 시 None.
    realized_profit: int | None = None
    realized_profit_rate: float | None = None


class BalanceResponse(CamelModel):
    initial_capital: int = 0
    deposit: int = 0
    orderable_cash: int = 0
    next_day_settlement_amount: int = 0
    d2_settlement_amount: int = 0
    purchase_amount: int = 0
    total_eval_amount: int = 0
    stock_eval_amount: int = 0
    total_profit_loss: int = 0
    total_profit_rate: float = 0.0
    net_asset: int = 0
    items: list[BalanceItemResponse] = []


class EquityCurvePoint(CamelModel):
    """30일 자산 곡선 한 지점."""

    date: str  # YYYY-MM-DD (KST 영업일 기준)
    net_asset: int
