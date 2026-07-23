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
    import app.domains.ai_log.models  # noqa: F401
    import app.domains.disclosure.models  # noqa: F401
    import app.domains.fundamental.models  # noqa: F401
    import app.domains.market_index.models  # noqa: F401
    import app.domains.portfolio.models  # noqa: F401
    import app.domains.scan_detail.models  # noqa: F401
    import app.domains.scan_log.models  # noqa: F401
    import app.domains.setting.models  # noqa: F401
    import app.domains.stock.models  # noqa: F401
    import app.domains.trade.models  # noqa: F401
