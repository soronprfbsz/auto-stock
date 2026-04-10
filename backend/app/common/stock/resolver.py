"""종목명 조회 서비스 — stock 테이블을 정규화 소스로 사용

조회 순서: 인메모리 캐시 → DB stock 테이블 → KIS API (+ DB 저장)
"""

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.stock.code import normalize_stock_code
from app.domains.stock.models import Stock

logger = structlog.get_logger()

# 프로세스 내 인메모리 캐시 (DB 호출 최소화)
_cache: dict[str, str] = {}


async def resolve_stock_name(
    db: AsyncSession,
    stock_code: str,
    kis_stock: object | None = None,
) -> str:
    """종목명 조회. 캐시 → DB → KIS API 순서로 폴백."""
    normalized_code = normalize_stock_code(stock_code)
    if normalized_code in _cache:
        return _cache[normalized_code]

    row = (await db.execute(
        select(Stock).where(Stock.stock_code == normalized_code)
    )).scalar_one_or_none()
    if row:
        _cache[normalized_code] = row.stock_name
        return row.stock_name

    name = stock_code
    if kis_stock:
        try:
            price_data = await kis_stock.get_price(stock_code)
            if price_data.stock_name and price_data.stock_name != stock_code:
                name = price_data.stock_name
        except Exception:
            pass

    if name != stock_code:
        await _ensure_stock_isolated(normalized_code, name)
        _cache[normalized_code] = name
    # KIS에서 이름 못 가져오면 캐시에 넣지 않음 → 다음 호출에서 재시도
    return name


async def ensure_stock_registered(
    db: AsyncSession, stock_code: str, stock_name: str,
    kis_stock: object | None = None,
) -> None:
    """stock 테이블에 종목이 없으면 등록 (매수 시 호출).

    stock_name이 stock_code와 같으면 (이름 미확인) KIS API로 재시도.
    별도 세션으로 INSERT하여 호출자의 트랜잭션과 충돌하지 않도록 함.
    """
    # 이름이 코드와 같으면 KIS에서 다시 시도
    normalized_code = normalize_stock_code(stock_code)
    if not stock_name or stock_name == stock_code:
        if kis_stock:
            try:
                price_data = await kis_stock.get_price(stock_code)
                if price_data.stock_name and price_data.stock_name != stock_code:
                    stock_name = price_data.stock_name
            except Exception:
                pass
    if not stock_name or stock_name == stock_code:
        return

    await _ensure_stock_isolated(normalized_code, stock_name)
    _cache[normalized_code] = stock_name


async def _ensure_stock_isolated(stock_code: str, stock_name: str) -> None:
    """별도 DB 세션으로 stock 테이블 upsert — 호출자 트랜잭션과 격리"""
    try:
        from app.common.database import async_session_factory

        async with async_session_factory() as session:
            existing = (await session.execute(
                select(Stock).where(Stock.stock_code == stock_code)
            )).scalar_one_or_none()
            if existing:
                if existing.stock_name != stock_name:
                    existing.stock_name = stock_name
                    await session.commit()
                return
            session.add(Stock(stock_code=stock_code, stock_name=stock_name))
            await session.commit()
            logger.info("stock 테이블 등록", stock_code=stock_code, stock_name=stock_name)
    except Exception as e:
        logger.debug("stock 테이블 등록 실패 (무시)", stock_code=stock_code, error=str(e))


async def load_stock_name_map(db: AsyncSession) -> dict[str, str]:
    """stock 테이블에서 stock_code→stock_name 전체 매핑 로드"""
    result = await db.execute(select(Stock.stock_code, Stock.stock_name))
    return {row.stock_code: row.stock_name for row in result.all()}


async def bulk_resolve(
    db: AsyncSession,
    stock_codes: list[str],
    kis_stock: object | None = None,
) -> dict[str, str]:
    """여러 종목 일괄 조회"""
    result = {}
    for code in stock_codes:
        result[code] = await resolve_stock_name(db, code, kis_stock)
    return result
