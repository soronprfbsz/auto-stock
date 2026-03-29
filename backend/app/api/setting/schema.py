from app.common.schema import CamelModel


class SettingResponse(CamelModel):
    id: str
    category: str
    key: str
    value: dict
    description: str | None = None


class SettingUpdateRequest(CamelModel):
    category: str
    key: str
    value: dict
    description: str | None = None


class TradingRuleResponse(CamelModel):
    id: str
    name: str
    description: str | None = None
    rule_type: str
    rule_config: dict
    priority: int
    is_active: bool


class StrategyConfigResponse(CamelModel):
    id: str
    name: str
    display_name: str
    category: str
    config: dict
    is_active: bool


class StrategyConfigCreateRequest(CamelModel):
    name: str
    display_name: str
    category: str
    config: dict
    is_active: bool = False


class TradingRuleUpdateRequest(CamelModel):
    is_active: bool | None = None


class StrategyConfigUpdateRequest(CamelModel):
    display_name: str | None = None
    config: dict | None = None
    is_active: bool | None = None


class EngineParamsResponse(CamelModel):
    """엔진 전략 파라미터 (거래 비용, 쿨다운, 시초가 대기시간 등)"""

    commission_rate: float
    tax_rate: float
    ai_call_cooldown_sec: int
    market_open_buffer_min: int
    market_close_exit_time: str
    min_confidence: float
