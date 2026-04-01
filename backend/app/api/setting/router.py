from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.schema import (
    EngineParamsResponse,
    StrategyConfigCreateRequest,
    StrategyConfigResponse,
    StrategyConfigUpdateRequest,
)
from app.api.setting.service import SettingService
from app.common.dependency import get_db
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
