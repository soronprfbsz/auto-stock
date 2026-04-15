from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.setting.models import StrategyConfig


class SettingRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_config_id_by_strategy_type(self, strategy_type: str) -> str | None:
        """strategy_type으로 strategy_config.id 조회"""
        from sqlalchemy import String, cast

        result = await self._db.execute(
            select(StrategyConfig.id).where(
                cast(StrategyConfig.config["strategy_type"], String) == strategy_type,
            )
        )
        return result.scalar_one_or_none()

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

    async def find_active_strategy_configs(self, category: str) -> list[StrategyConfig]:
        """특정 카테고리의 모든 활성 설정 반환"""
        result = await self._db.execute(
            select(StrategyConfig)
            .where(StrategyConfig.category == category, StrategyConfig.is_active)
            .order_by(StrategyConfig.updated_at.desc())
        )
        return list(result.scalars().all())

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
