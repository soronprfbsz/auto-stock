from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from app.setting.model import Setting, TradingRule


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
        result = await self._db.execute(
            select(TradingRule).where(TradingRule.is_active == True).order_by(TradingRule.priority)
        )
        return list(result.scalars().all())
