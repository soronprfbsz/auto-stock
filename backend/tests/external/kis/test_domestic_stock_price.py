"""현재가 조회(inquire-price) 파싱 테스트.

`prdy_vrss_vol_rate`(전일 대비 거래량 비율)는 등락률순위 API가 `prdy_vol` 을
주지 않는 종목의 **RVOL 대체 소스**다(2026-07-30). 매핑이 끊기면 daytrading
스크리너가 급등주 유니버스를 다시 통째로 놓치므로 회귀를 여기서 막는다.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.domestic_stock import KisDomesticStock


@pytest.fixture
def stock_api():
    api = KisDomesticStock.__new__(KisDomesticStock)
    api._client = MagicMock()
    api._client.get = AsyncMock()
    api._cano = "50179678"
    api._acnt_prdt_cd = "01"
    return api


@pytest.mark.asyncio
async def test_get_price_maps_prev_volume_rate(stock_api):
    stock_api._client.get.return_value = {
        "output": {
            "stck_prpr": "4990",
            "prdy_vrss": "255",
            "prdy_ctrt": "5.39",
            "acml_vol": "292302",
            "acml_tr_pbmn": "1500000000",
            "prdy_vrss_vol_rate": "202.44",
        }
    }
    price = await stock_api.get_price("214330")
    assert price.current_price == 4990
    assert price.prev_volume_rate_pct == pytest.approx(202.44)


@pytest.mark.asyncio
async def test_get_price_missing_volume_rate_defaults_to_zero(stock_api):
    """KIS 가 필드를 비우거나 아예 안 주면 0 — 호출부가 '판정 불가'로 다룬다."""
    stock_api._client.get.return_value = {"output": {"stck_prpr": "4990", "prdy_vrss_vol_rate": ""}}
    price = await stock_api.get_price("002210")
    assert price.prev_volume_rate_pct == 0.0

    stock_api._client.get.return_value = {"output": {"stck_prpr": "4990"}}
    price = await stock_api.get_price("002210")
    assert price.prev_volume_rate_pct == 0.0
