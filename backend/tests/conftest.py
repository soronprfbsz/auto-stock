"""공통 테스트 픽스처"""

import pytest_asyncio
from sqlalchemy import Column, String, Table
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from sqlalchemy.ext.compiler import compiles

from app.common.database import Base


# scan_detail 은 postgres 전용 타입(JSONB/UUID)을 쓴다. 인메모리 SQLite 에서 DDL 이
# 컴파일되도록 테스트 한정으로 렌더링만 대체한다 (운영 모델은 그대로 postgres 타입).
@compiles(JSONB, "sqlite")
def _compile_jsonb_sqlite(type_, compiler, **kw):  # noqa: ARG001
    return "JSON"


@compiles(UUID, "sqlite")
def _compile_uuid_sqlite(type_, compiler, **kw):  # noqa: ARG001
    return "VARCHAR(36)"


# Disclosure 모델 등록 (FK 참조 전에 strategy_config 스텁 테이블을 먼저 metadata에 등록)
_strategy_config_stub = Table(
    "strategy_config",
    Base.metadata,
    Column("id", String, primary_key=True),
    keep_existing=True,  # 이미 등록된 경우 무시
)

# strategy_config 스텁 등록 후 임포트해야 disclosure 의 FK 가 해소된다.
# scan_log/ai_decision 은 scan_detail 의 FK 대상이라 metadata 등록만 필요하다(테이블은
# 만들지 않는다). 스텁 Table 로 대신하면 실제 모델을 import 하는 다른 테스트에서
# "Table is already defined" 로 충돌하므로 실물 모델을 등록한다.
import app.domains.ai_log.models  # noqa: F401, E402
import app.domains.disclosure.models  # noqa: F401, E402
import app.domains.scan_detail.models  # noqa: F401, E402
import app.domains.scan_log.models  # noqa: F401, E402


@pytest_asyncio.fixture
async def db_session():
    """인메모리 SQLite 기반 비동기 DB 세션 (통합 테스트용)."""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)

    async with engine.begin() as conn:
        # strategy_config 스텁 + disclosure + scan_detail + scan_log 테이블만 생성.
        # ai_decision (scan_detail 의 FK 대상) 테이블은 만들지 않는다 —
        # SQLite 는 PRAGMA foreign_keys 가 기본 OFF 라 참조 무결성을 강제하지 않는다.
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    _strategy_config_stub,
                    app.domains.disclosure.models.Disclosure.__table__,
                    app.domains.scan_detail.models.ScanDetail.__table__,
                    app.domains.scan_log.models.ScanLog.__table__,
                ],
            )
        )

    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session

    await engine.dispose()
