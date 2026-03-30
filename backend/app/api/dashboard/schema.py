from app.common.schema import CamelModel


class DashboardSummaryResponse(CamelModel):
    initial_capital: int = 0
    total_asset: int = 0
    total_profit_loss: int = 0
    profit_rate: float = 0.0
    holding_count: int = 0
    today_trade_count: int = 0
    today_buy_count: int = 0
    today_sell_count: int = 0


class EngineStatusResponse(CamelModel):
    is_data_collector_running: bool = False
    is_trading_engine_running: bool = False
    is_real_mode: bool = False
    watched_stock_count: int = 0
