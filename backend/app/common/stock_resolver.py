"""종목명 조회 서비스 — stock 테이블을 정규화 소스로 사용

조회 순서: 인메모리 캐시 → DB stock 테이블 → KIS API (+ DB 저장)
"""

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.stock.model import Stock

logger = structlog.get_logger()

# 프로세스 내 인메모리 캐시 (DB 호출 최소화)
_cache: dict[str, str] = {}


async def resolve_stock_name(
    db: AsyncSession,
    stock_code: str,
    kis_stock: object | None = None,
) -> str:
    """종목명 조회. 캐시 → DB → KIS API 순서로 폴백."""
    if stock_code in _cache:
        return _cache[stock_code]

    row = (await db.execute(
        select(Stock).where(Stock.stock_code == stock_code)
    )).scalar_one_or_none()
    if row:
        _cache[stock_code] = row.stock_name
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
        await _ensure_stock(db, stock_code, name)

    _cache[stock_code] = name
    return name


async def ensure_stock_registered(db: AsyncSession, stock_code: str, stock_name: str) -> None:
    """stock 테이블에 종목이 없으면 등록 (매수 시 호출)"""
    if stock_code in _cache:
        return
    await _ensure_stock(db, stock_code, stock_name)
    _cache[stock_code] = stock_name


async def _ensure_stock(db: AsyncSession, stock_code: str, stock_name: str) -> None:
    """stock 테이블에 upsert"""
    existing = (await db.execute(
        select(Stock).where(Stock.stock_code == stock_code)
    )).scalar_one_or_none()
    if existing:
        if existing.stock_name != stock_name and stock_name != stock_code:
            existing.stock_name = stock_name
            try:
                await db.commit()
            except Exception:
                await db.rollback()
        return
    db.add(Stock(stock_code=stock_code, stock_name=stock_name))
    try:
        await db.commit()
    except Exception:
        await db.rollback()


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
