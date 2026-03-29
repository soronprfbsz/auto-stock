from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.repository import SettingRepository


class SettingService:
    def __init__(self, db: AsyncSession) -> None:
        self._repo = SettingRepository(db)

    async def get_all_settings(self):
        return await self._repo.find_all_settings()

    async def get_all_rules(self):
        return await self._repo.find_all_rules()

    async def get_all_strategy_configs(self):
        return await self._repo.find_all_strategy_configs()

    async def get_active_strategy_config(self, category: str):
        return await self._repo.find_active_strategy_config(category)

    async def create_strategy_config(self, name, display_name, category, config, is_active):
        return await self._repo.create_strategy_config(
            name=name, display_name=display_name, category=category, config=config, is_active=is_active
        )

    async def update_strategy_config(self, config_id, **kwargs):
        return await self._repo.update_strategy_config(config_id, **kwargs)

    async def update_trading_rule(self, rule_id: str, **kwargs):
        return await self._repo.update_trading_rule(rule_id, **kwargs)
