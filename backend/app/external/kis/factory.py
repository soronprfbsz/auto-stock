"""KIS 클라이언트 팩토리 — 반복되는 초기화 패턴 공통화"""

import redis.asyncio as aioredis

from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient


async def create_kis_stock(redis_client: aioredis.Redis) -> KisDomesticStock:
    """현재 거래 모드에 맞는 KisDomesticStock 인스턴스 생성"""
    mode = await get_trading_mode(redis_client)
    auth = KisAuth(redis_client=redis_client, mode=mode)
    return KisDomesticStock(KisRestClient(auth))
