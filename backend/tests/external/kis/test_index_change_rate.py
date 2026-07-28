"""지수 등락률 조회가 '업종 현재지수' TR을 쓰는지 검증.

회귀 배경: `get_index_change_rate` 가 **주식 현재가**(inquire-price, FHKST01010100)
경로에 업종 구분코드 `"U"` 를 넘겨 KIS가 `ERROR INVALID FID_COND_MRKT_DIV_CODE` 로
거부했다. 라이브에서는 IndexSession 이 매 스캔 None 으로 채워져 지수 컨텍스트가
통째로 비었다(breakout·pullback 로그에서 확인, 2026-07-28).
"""

from unittest.mock import AsyncMock

import pytest

from app.external.kis.constants import API_PATHS
from app.external.kis.domestic_stock import KisDomesticStock


def _stock_with(response: dict) -> tuple[KisDomesticStock, AsyncMock]:
    client = AsyncMock()
    client.get = AsyncMock(return_value=response)
    return KisDomesticStock(client), client


@pytest.mark.asyncio
async def test_uses_index_price_path_not_stock_price():
    """주식 현재가(inquire-price)가 아니라 업종 현재지수 경로를 호출해야 한다."""
    stock, client = _stock_with({"output": {"bstp_nmix_prdy_ctrt": "-1.5"}})

    await stock.get_index_change_rate("0001")

    called_path = client.get.call_args[0][0]
    assert called_path == API_PATHS["index_price"]
    assert called_path != API_PATHS["price"]


@pytest.mark.asyncio
async def test_sends_index_market_div_code():
    """업종 조회이므로 fid_cond_mrkt_div_code 는 'U' 여야 한다."""
    stock, client = _stock_with({"output": {"bstp_nmix_prdy_ctrt": "0.8"}})

    await stock.get_index_change_rate("1001")

    params = client.get.call_args.kwargs["params"]
    assert params["fid_cond_mrkt_div_code"] == "U"
    assert params["fid_input_iscd"] == "1001"


@pytest.mark.asyncio
async def test_parses_index_change_rate_field():
    """등락률은 업종 지수 필드(bstp_nmix_prdy_ctrt)에서 읽는다."""
    stock, _ = _stock_with({"output": {"bstp_nmix_prdy_ctrt": "-2.37"}})

    assert await stock.get_index_change_rate("0001") == pytest.approx(-2.37)


@pytest.mark.asyncio
async def test_missing_field_returns_zero():
    """응답에 등락률이 없으면 0.0 (호출부는 fail-safe 로 None 처리)."""
    stock, _ = _stock_with({"output": {}})

    assert await stock.get_index_change_rate("0001") == 0.0
