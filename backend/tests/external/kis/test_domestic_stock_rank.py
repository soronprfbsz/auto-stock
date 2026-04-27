"""거래량/등락률 순위분석 API 테스트"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.models import RankItem


@pytest.fixture
def mock_client():
    client = MagicMock()
    client.get = AsyncMock()
    return client


@pytest.fixture
def stock_api(mock_client):
    api = KisDomesticStock.__new__(KisDomesticStock)
    api._client = mock_client
    api._cano = "50179678"
    api._acnt_prdt_cd = "01"
    return api


@pytest.mark.asyncio
async def test_get_volume_rank_returns_rank_items(stock_api, mock_client):
    mock_client.get.return_value = {
        "output": [
            {
                "mksc_shrn_iscd": "005930",
                "hts_kor_isnm": "삼성전자",
                "stck_prpr": "72000",
                "prdy_ctrt": "2.50",
                "acml_vol": "30000000",
                "prdy_vol": "15000000",
                "vol_inrt": "200.00",
            },
        ]
    }
    result = await stock_api.get_volume_rank()
    assert len(result) == 1
    assert isinstance(result[0], RankItem)
    assert result[0].stock_code == "005930"
    assert result[0].stock_name == "삼성전자"
    assert result[0].current_price == 72000
    assert result[0].change_rate == 2.50
    assert result[0].volume == 30000000
    assert result[0].volume_change_rate == 200.00


@pytest.mark.asyncio
async def test_get_change_rank_returns_rank_items(stock_api, mock_client):
    mock_client.get.return_value = {
        "output": [
            {
                "mksc_shrn_iscd": "000660",
                "hts_kor_isnm": "SK하이닉스",
                "stck_prpr": "190000",
                "prdy_ctrt": "5.30",
                "acml_vol": "8000000",
                "prdy_vol": "4000000",
                "vol_inrt": "100.00",
            },
        ]
    }
    result = await stock_api.get_change_rank()
    assert len(result) == 1
    assert result[0].stock_code == "000660"
    assert result[0].change_rate == 5.30


@pytest.mark.asyncio
async def test_get_volume_rank_filters_empty_stock_code(stock_api, mock_client):
    """종목코드 없는 항목은 필터링되어야 함"""
    mock_client.get.return_value = {
        "output": [
            {
                "mksc_shrn_iscd": "005930",
                "hts_kor_isnm": "삼성전자",
                "stck_prpr": "72000",
                "prdy_ctrt": "2.50",
                "acml_vol": "30000000",
                "prdy_vol": "15000000",
                "vol_inrt": "200.00",
            },
            {
                "mksc_shrn_iscd": "",
                "hts_kor_isnm": "",
                "stck_prpr": "0",
                "prdy_ctrt": "0",
                "acml_vol": "0",
                "prdy_vol": "0",
                "vol_inrt": "0",
            },
        ]
    }
    result = await stock_api.get_volume_rank()
    assert len(result) == 1
    assert result[0].stock_code == "005930"


@pytest.mark.asyncio
async def test_get_volume_rank_empty_output(stock_api, mock_client):
    """output이 비어있으면 빈 리스트 반환"""
    mock_client.get.return_value = {"output": []}
    result = await stock_api.get_volume_rank()
    assert result == []


@pytest.mark.asyncio
async def test_get_change_rank_lower_uses_negative_rate_range(stock_api, mock_client):
    """하락률 조회 시 fid_rsfl_rate1=-30, fid_rsfl_rate2=0 으로 음수 등락률 범위 지정"""
    mock_client.get.return_value = {"output": []}
    await stock_api.get_change_rank(is_upper=False)

    call_kwargs = mock_client.get.call_args
    params = call_kwargs[1]["params"] if call_kwargs[1] else call_kwargs[0][2]
    assert params["fid_rsfl_rate1"] == "-30"
    assert params["fid_rsfl_rate2"] == "0"


@pytest.mark.asyncio
async def test_get_change_rank_upper_uses_sort_code_0(stock_api, mock_client):
    """상승률 조회 시 fid_rank_sort_cls_code=0 사용"""
    mock_client.get.return_value = {"output": []}
    await stock_api.get_change_rank(is_upper=True)

    call_kwargs = mock_client.get.call_args
    params = call_kwargs[1]["params"] if call_kwargs[1] else call_kwargs[0][2]
    assert params["fid_rank_sort_cls_code"] == "0"
