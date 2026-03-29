from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.schema import (
    EngineParamsResponse,
    SettingResponse,
    StrategyConfigCreateRequest,
    StrategyConfigResponse,
    StrategyConfigUpdateRequest,
    TradingRuleResponse,
    TradingRuleUpdateRequest,
)
from app.api.setting.service import SettingService
from app.common.dependency import get_db
from app.common.seeds import reset_to_defaults
from app.common.schema import ListResponse
from app.worker.engine.engine import (
    AI_CALL_COOLDOWN_SEC,
    MARKET_CLOSE_EXIT_HOUR,
    MARKET_CLOSE_EXIT_MIN,
    MARKET_OPEN_BUFFER_MIN,
)
from app.worker.engine.executor.risk_manager import (
    COMMISSION_RATE,
    TAX_RATE,
)
from app.worker.engine.strategies.scalping import MIN_CONFIDENCE

router = APIRouter()


@router.get("", response_model=ListResponse[SettingResponse])
async def get_settings(db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    settings_list = await service.get_all_settings()
    items = [
        SettingResponse(id=s.id, category=s.category, key=s.key, value=s.value, description=s.description)
        for s in settings_list
    ]
    return ListResponse(items=items)


@router.get("/trading-rules", response_model=ListResponse[TradingRuleResponse])
async def get_trading_rules(db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    rules = await service.get_all_rules()
    items = [
        TradingRuleResponse(
            id=r.id,
            name=r.name,
            description=r.description,
            rule_type=r.rule_type,
            rule_config=r.rule_config,
            priority=r.priority,
            is_active=r.is_active,
        )
        for r in rules
    ]
    return ListResponse(items=items)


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
    """엔진 전략 파라미터 (거래 비용, 쿨다운, 시초가 대기시간) 조회"""
    return EngineParamsResponse(
        commission_rate=COMMISSION_RATE,
        tax_rate=TAX_RATE,
        ai_call_cooldown_sec=AI_CALL_COOLDOWN_SEC,
        market_open_buffer_min=MARKET_OPEN_BUFFER_MIN,
        market_close_exit_time=f"{MARKET_CLOSE_EXIT_HOUR}:{MARKET_CLOSE_EXIT_MIN:02d}",
        min_confidence=MIN_CONFIDENCE,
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


@router.patch("/trading-rules/{rule_id}", response_model=TradingRuleResponse)
async def update_trading_rule(rule_id: str, body: TradingRuleUpdateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    updates = body.model_dump(exclude_none=True)
    rule = await service.update_trading_rule(rule_id, **updates)
    if not rule:
        raise HTTPException(status_code=404, detail="Trading rule not found")
    return TradingRuleResponse(
        id=rule.id, name=rule.name, description=rule.description,
        rule_type=rule.rule_type, rule_config=rule.rule_config,
        priority=rule.priority, is_active=rule.is_active,
    )


@router.patch("/strategy-configs/{config_id}", response_model=StrategyConfigResponse)
async def update_strategy_config(config_id: str, body: StrategyConfigUpdateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    updates = body.model_dump(exclude_none=True)
    config = await service.update_strategy_config(config_id, **updates)
    if not config:
        raise HTTPException(status_code=404, detail="Strategy config not found")
    if updates.get("is_active") is True and config.category == "strategy":
        from app.api.setting.repository import SettingRepository

        repo = SettingRepository(db)
        await repo.deactivate_other_strategy_configs(config_id, config.category)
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
    """전략 설정과 매매 원칙을 시스템 기본값으로 초기화"""
    await reset_to_defaults(db)
    return {"message": "설정이 시스템 기본값으로 초기화되었습니다."}
