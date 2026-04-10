from app.common.schema import CamelModel


class EngineStatusResponse(CamelModel):
    is_data_collector_running: bool = False
    is_trading_engine_running: bool = False
    is_real_mode: bool = False
