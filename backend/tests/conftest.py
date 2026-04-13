"""공통 테스트 픽스처"""

import pytest_asyncio
from sqlalchemy import Column, String, Table
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.common.database import Base

# Disclosure 모델 등록 (FK 참조 전에 strategy_config 스텁 테이블을 먼저 metadata에 등록)
_strategy_config_stub = Table(
    "strategy_config",
    Base.metadata,
    Column("id", String, primary_key=True),
    keep_existing=True,  # 이미 등록된 경우 무시
)

import app.domains.disclosure.models  # noqa: F401, E402  (stub 등록 후 임포트해야 FK 해소)


@pytest_asyncio.fixture
async def db_session():
    """인메모리 SQLite 기반 비동기 DB 세션 (통합 테스트용)."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    async with engine.begin() as conn:
        # strategy_config 스텁 + disclosure 테이블만 생성
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[_strategy_config_stub, app.domains.disclosure.models.Disclosure.__table__],
            )
        )

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()
