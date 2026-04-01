import redis.asyncio as aioredis
from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.schema import (
    EngineParamsResponse,
    RsiScanResponse,
    RsiScanCandidateResponse,
    StrategyConfigCreateRequest,
    StrategyConfigResponse,
    StrategyConfigUpdateRequest,
)
from app.api.setting.service import SettingService
from app.common.dependency import get_db, get_redis
from app.common.exception import NotFoundError, ValidationError
from app.common.schema import ListResponse
from app.common.seeds import reset_to_defaults
from app.worker.engine.constants import (
    AI_BLOCK_MIN_CONFIDENCE,
    EVAL_COOLDOWN_SEC,
    MARKET_CLOSE_EXIT_HOUR,
    MARKET_CLOSE_EXIT_MIN,
    MARKET_OPEN_BUFFER_MIN,
)
from app.worker.engine.executor.risk_manager import (
    COMMISSION_RATE,
    TAX_RATE,
)

router = APIRouter()



@router.get("/strategy-configs", response_model=ListResponse[StrategyConfigResponse])
async def get_strategy_configs(db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    configs = await service.get_all_strategy_configs()
    items = [
        StrategyConfigResponse(
            id=c.id,
            name=c.name,
            display_name=c.display_name,
            category=c.category,
            config=c.config,
            is_active=c.is_active,
        )
        for c in configs
    ]
    return ListResponse(items=items)


@router.get("/engine-params", response_model=EngineParamsResponse)
async def get_engine_params():
    """엔진 파라미터 (거래 비용, 장 마감 시간) 조회"""
    return EngineParamsResponse(
        commission_rate=COMMISSION_RATE,
        tax_rate=TAX_RATE,
        eval_cooldown_sec=EVAL_COOLDOWN_SEC,
        market_open_buffer_min=MARKET_OPEN_BUFFER_MIN,
        market_close_exit_time=f"{MARKET_CLOSE_EXIT_HOUR}:{MARKET_CLOSE_EXIT_MIN:02d}",
        min_confidence=AI_BLOCK_MIN_CONFIDENCE,
    )


@router.post("/strategy-configs", response_model=StrategyConfigResponse, status_code=201)
async def create_strategy_config(body: StrategyConfigCreateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    config = await service.create_strategy_config(
        name=body.name,
        display_name=body.display_name,
        category=body.category,
        config=body.config,
        is_active=body.is_active,
    )
    return StrategyConfigResponse(
        id=config.id,
        name=config.name,
        display_name=config.display_name,
        category=config.category,
        config=config.config,
        is_active=config.is_active,
    )


@router.patch("/strategy-configs/{config_id}", response_model=StrategyConfigResponse)
async def update_strategy_config(config_id: str, body: StrategyConfigUpdateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    updates = body.model_dump(exclude_none=True)
    config = await service.update_strategy_config(config_id, **updates)
    if not config:
        raise NotFoundError("Strategy config not found")
    if updates.get("is_active") is True and config.category == "strategy":
        from app.api.setting.repository import SettingRepository

        repo = SettingRepository(db)
        active_configs = await repo.find_active_strategy_configs("strategy")
        total_alloc = sum(
            c.config.get("capital_allocation_pct", 0) for c in active_configs
        )
        if total_alloc > 1.0:
            raise ValidationError(
                f"활성 전략의 자금 배분 합계가 100%를 초과합니다: {total_alloc:.0%}"
            )
    return StrategyConfigResponse(
        id=config.id,
        name=config.name,
        display_name=config.display_name,
        category=config.category,
        config=config.config,
        is_active=config.is_active,
    )


@router.post("/reset-defaults", status_code=200)
async def reset_settings_to_defaults(db: AsyncSession = Depends(get_db)):
    """전략 설정을 시스템 기본값으로 초기화"""
    await reset_to_defaults(db)
    return {"message": "설정이 시스템 기본값으로 초기화되었습니다."}


@router.post(
    "/strategy-configs/{config_id}/rsi-scan",
    response_model=RsiScanResponse,
    summary="RSI 모멘텀 스캔 수동 실행",
)
async def run_rsi_momentum_scan(
    config_id: str,
    db: AsyncSession = Depends(get_db),
    redis: aioredis.Redis = Depends(get_redis),
):
    """swing_rsi_momentum 전략의 종목 선정 스캔을 수동으로 실행합니다.
    장 마감 후 언제든 실행 가능하며, 결과는 공시 분석 목록에 저장됩니다.
    """
    from app.api.setting.repository import SettingRepository
    config = await SettingRepository(db).find_strategy_config_by_id(config_id)
    if not config:
        raise NotFoundError("Strategy config not found")
    if config.config.get("strategy_type") != "swing_rsi_momentum":
        raise ValidationError("RSI 모멘텀 전략에만 사용 가능합니다")

    from app.worker.swing.rsi_scan_service import RsiMomentumScanService
    svc = RsiMomentumScanService(db, redis, config.config)
    candidates = await svc.run()

    new_candidates = [c for c in candidates if c.ai_verdict != "already_registered"]
    return RsiScanResponse(
        count=len(new_candidates),
        market_regime=svc._market_regime,
        candidates=[
            RsiScanCandidateResponse(
                stock_code=c.stock_code,
                corp_name=c.corp_name,
                rsi=c.rsi,
                is_new_crossover=c.is_new_crossover,
                momentum_score=c.momentum_score,
                performance_3m=c.performance_3m,
                bb_upper=c.bb_upper,
                ai_verdict=c.ai_verdict,
                detail=c.detail,
            )
            for c in candidates
        ],
    )
