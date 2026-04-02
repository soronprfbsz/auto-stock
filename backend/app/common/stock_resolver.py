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
    """종목명 조회. 캐시 → DB → KIS API 순서로 폴백.

    Args:
        db: AsyncSession
        stock_code: 종목코드 (6자리)
        kis_stock: KisDomesticStock 인스턴스 (KIS API 폴백용, 없으면 DB만 사용)

    Returns:
        종목명 (조회 실패 시 stock_code 반환)
    """
    # 1. 인메모리 캐시
    if stock_code in _cache:
        return _cache[stock_code]

    # 2. DB stock 테이블
    row = (await db.execute(
        select(Stock).where(Stock.stock_code == stock_code)
    )).scalar_one_or_none()
    if row:
        _cache[stock_code] = row.stock_name
        return row.stock_name

    # 3. KIS API → DB 저장
    name = stock_code
    if kis_stock:
        try:
            price_data = await kis_stock.get_price(stock_code)
            if price_data.stock_name and price_data.stock_name != stock_code:
                name = price_data.stock_name
        except Exception:
            pass

    # DB에 upsert
    if name != stock_code:
        db.add(Stock(stock_code=stock_code, stock_name=name))
        try:
            await db.commit()
        except Exception:
            await db.rollback()

    _cache[stock_code] = name
    return name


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
