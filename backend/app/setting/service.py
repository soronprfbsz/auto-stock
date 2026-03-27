from sqlalchemy.ext.asyncio import AsyncSession
from app.setting.repository import SettingRepository


class SettingService:
    def __init__(self, db: AsyncSession) -> None:
        self._repo = SettingRepository(db)

    async def get_all_settings(self):
        return await self._repo.find_all_settings()

    async def get_all_rules(self):
        return await self._repo.find_all_rules()
