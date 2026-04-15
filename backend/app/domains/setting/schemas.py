from app.common.schema import CamelModel


class StrategyConfigResponse(CamelModel):
    id: str
    name: str
    display_name: str
    category: str
    config: dict
    is_active: bool
    color: str | None = None
    sort_order: int = 99
    scan_tag: str | None = None


class StrategyConfigCreateRequest(CamelModel):
    name: str
    display_name: str
    category: str
    config: dict
    is_active: bool = False


class StrategyConfigUpdateRequest(CamelModel):
    display_name: str | None = None
    sort_order: int | None = None
    config: dict | None = None
    is_active: bool | None = None


class ScanCandidateResponse(CamelModel):
    stock_code: str
    corp_name: str
    score: int
    headline: str
    detail: str
    tags: list[str]
    is_actionable: bool


class ScanResponse(CamelModel):
    strategy_type: str
    count: int
    candidates: list[ScanCandidateResponse]


class EngineParamsResponse(CamelModel):
    """엔진 전략 파라미터 (거래 비용, 쿨다운, 시초가 대기시간 등)"""

    commission_rate: float
    tax_rate: float
    eval_cooldown_sec: int
    market_open_buffer_min: int
    market_close_exit_time: str
    min_confidence: float
    market_hours: dict | None = None


class ScanTaskCreatedResponse(CamelModel):
    """수동 스캔 비동기 요청 접수 응답"""

    task_id: str
    status: str = "pending"


class ScanTaskResponse(CamelModel):
    """수동 스캔 태스크 상태/결과 조회 응답"""

    task_id: str
    status: str  # pending / running / completed / failed
    result: ScanResponse | None = None
    error: str | None = None
