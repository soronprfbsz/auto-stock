from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.model import Setting, StrategyConfig, TradingRule


class SettingRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_all_settings(self) -> list[Setting]:
        result = await self._db.execute(select(Setting).order_by(Setting.category, Setting.key))
        return list(result.scalars().all())

    async def find_all_rules(self) -> list[TradingRule]:
        result = await self._db.execute(select(TradingRule).order_by(TradingRule.priority))
        return list(result.scalars().all())

    async def find_active_rules(self) -> list[TradingRule]:
        result = await self._db.execute(select(TradingRule).where(TradingRule.is_active).order_by(TradingRule.priority))
        return list(result.scalars().all())

    async def find_rule_by_id(self, rule_id: str) -> TradingRule | None:
        result = await self._db.execute(select(TradingRule).where(TradingRule.id == rule_id))
        return result.scalar_one_or_none()

    async def update_trading_rule(self, rule_id: str, **kwargs) -> TradingRule | None:
        rule = await self.find_rule_by_id(rule_id)
        if not rule:
            return None
        for key, value in kwargs.items():
            if value is not None:
                setattr(rule, key, value)
        await self._db.commit()
        await self._db.refresh(rule)
        return rule

    async def find_all_strategy_configs(self) -> list[StrategyConfig]:
        result = await self._db.execute(select(StrategyConfig).order_by(StrategyConfig.category, StrategyConfig.name))
        return list(result.scalars().all())

    async def find_active_strategy_config(self, category: str) -> StrategyConfig | None:
        result = await self._db.execute(
            select(StrategyConfig)
            .where(StrategyConfig.category == category, StrategyConfig.is_active)
            .order_by(StrategyConfig.updated_at.desc())
            .limit(1)
        )
        return result.scalar_one_or_none()

    async def find_strategy_config_by_id(self, config_id: str) -> StrategyConfig | None:
        result = await self._db.execute(select(StrategyConfig).where(StrategyConfig.id == config_id))
        return result.scalar_one_or_none()

    async def create_strategy_config(self, **kwargs) -> StrategyConfig:
        config = StrategyConfig(**kwargs)
        self._db.add(config)
        await self._db.commit()
        await self._db.refresh(config)
        return config

    async def update_strategy_config(self, config_id: str, **kwargs) -> StrategyConfig | None:
        config = await self.find_strategy_config_by_id(config_id)
        if not config:
            return None
        for key, value in kwargs.items():
            if value is not None:
                setattr(config, key, value)
        await self._db.commit()
        await self._db.refresh(config)
        return config

    async def deactivate_other_strategy_configs(self, config_id: str, category: str) -> None:
        """같은 카테고리의 다른 설정을 비활성화"""
        await self._db.execute(
            update(StrategyConfig)
            .where(StrategyConfig.category == category, StrategyConfig.id != config_id)
            .values(is_active=False)
        )
        await self._db.commit()
