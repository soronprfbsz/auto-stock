from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession
from app.common.dependency import get_db
from app.common.schema import ListResponse
from app.setting.schema import SettingResponse, TradingRuleResponse
from app.setting.service import SettingService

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
            id=r.id, name=r.name, description=r.description,
            rule_type=r.rule_type, rule_config=r.rule_config,
            priority=r.priority, is_active=r.is_active,
        )
        for r in rules
    ]
    return ListResponse(items=items)
