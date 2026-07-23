import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.common.database import Base
from app.domains.fundamental.models import (
    Dividend,
    FinancialStatement,
    FundamentalRatio,
    FundamentalUniverse,
    PriceMonthly,
)


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda c: Base.metadata.create_all(
                c,
                tables=[
                    FinancialStatement.__table__,
                    FundamentalRatio.__table__,
                    Dividend.__table__,
                    PriceMonthly.__table__,
                    FundamentalUniverse.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()
