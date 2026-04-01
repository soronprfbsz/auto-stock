from app.common.schema import CamelModel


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


class StrategyConfigUpdateRequest(CamelModel):
    display_name: str | None = None
    config: dict | None = None
    is_active: bool | None = None


class RsiScanCandidateResponse(CamelModel):
    stock_code: str
    corp_name: str
    rsi: float
    is_new_crossover: bool
    momentum_score: float
    performance_3m: float
    bb_upper: float | None
    ai_verdict: str
    detail: str


class RsiScanResponse(CamelModel):
    count: int
    market_regime: str
    candidates: list[RsiScanCandidateResponse]


class EngineParamsResponse(CamelModel):
    """엔진 전략 파라미터 (거래 비용, 쿨다운, 시초가 대기시간 등)"""

    commission_rate: float
    tax_rate: float
    eval_cooldown_sec: int
    market_open_buffer_min: int
    market_close_exit_time: str
    min_confidence: float
