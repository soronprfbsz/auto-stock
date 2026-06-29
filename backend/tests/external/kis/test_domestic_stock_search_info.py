"""상품기본조회(search-stock-info) 종목명 조회 테스트.

inquire-price(get_price)는 hts_kor_isnm를 빈값으로 반환하므로, 종목명은
search-stock-info의 prdt_abrv_name(약어명)으로 조회한다.
"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.domestic_stock import KisDomesticStock


@pytest.fixture
def mock_client():
    client = MagicMock()
    client.get = AsyncMock()
    return client


@pytest.fixture
def stock_api(mock_client):
    api = KisDomesticStock.__new__(KisDomesticStock)
    api._client = mock_client
    return api


@pytest.mark.asyncio
async def test_get_stock_name_returns_abbreviated_name(stock_api, mock_client):
    """약어명(prdt_abrv_name)을 우선 반환한다."""
    mock_client.get.return_value = {
        "rt_cd": "0",
        "output": {"prdt_name": "금호타이어보통주", "prdt_abrv_name": "금호타이어"},
    }
    name = await stock_api.get_stock_name("073240")
    assert name == "금호타이어"
    # search-stock-info 경로/파라미터로 호출됐는지 확인
    _, kwargs = mock_client.get.call_args
    assert kwargs["params"]["PDNO"] == "073240"


@pytest.mark.asyncio
async def test_get_stock_name_falls_back_to_full_name(stock_api, mock_client):
    """약어명이 없으면 정식명(prdt_name)으로 폴백한다."""
    mock_client.get.return_value = {"output": {"prdt_name": "삼성전자보통주", "prdt_abrv_name": ""}}
    name = await stock_api.get_stock_name("005930")
    assert name == "삼성전자보통주"


@pytest.mark.asyncio
async def test_get_stock_name_returns_empty_when_missing(stock_api, mock_client):
    """이름 필드가 모두 비면 빈 문자열."""
    mock_client.get.return_value = {"output": {}}
    name = await stock_api.get_stock_name("999999")
    assert name == ""
