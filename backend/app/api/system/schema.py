"""시스템 Pydantic 스키마"""

from app.common.schema import CamelModel


class TradingModeRequest(CamelModel):
    """거래 모드 변경 요청"""

    mode: str  # "real" | "mock"
