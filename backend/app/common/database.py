from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.orm import DeclarativeBase

from app.config import settings

engine = create_async_engine(
    settings.database_url,
    echo=(settings.app_env == "development"),
    pool_pre_ping=True,
    pool_recycle=3600,
)
async_session_factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# Alembic이 모든 모델을 인식하도록 import
def import_models() -> None:
    """모든 SQLAlchemy 모델 import (Alembic autogenerate용)"""
    import app.api.ai_log.model  # noqa: F401
    import app.api.disclosure.model  # noqa: F401
    import app.api.portfolio.model  # noqa: F401
    import app.api.scan_detail.model  # noqa: F401
    import app.api.scan_log.model  # noqa: F401
    import app.api.setting.model  # noqa: F401
    import app.api.stock.model  # noqa: F401
    import app.api.trade.model  # noqa: F401
