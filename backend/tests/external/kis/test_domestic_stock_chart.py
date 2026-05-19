from unittest.mock import AsyncMock

import pytest

from app.external.kis.domestic_stock import KisDomesticStock


def _make_kis(monkeypatch, output2):
    kis = KisDomesticStock.__new__(KisDomesticStock)
    client = AsyncMock()
    client.get = AsyncMock(return_value={"output2": output2})
    kis._client = client
    return kis, client


@pytest.mark.asyncio
async def test_get_daily_price_range_maps_and_filters(monkeypatch):
    kis, client = _make_kis(
        monkeypatch,
        [
            {
                "stck_bsop_date": "20260518",
                "stck_clpr": "1100",
                "stck_oprc": "1000",
                "stck_hgpr": "1200",
                "stck_lwpr": "990",
                "acml_vol": "5000",
            },
            {"stck_bsop_date": "", "stck_clpr": "0"},
        ],
    )
    result = await kis.get_daily_price_range("005930", "20260501", "20260518")
    assert len(result) == 1
    assert result[0].date == "20260518"
    assert result[0].close_price == 1100
    assert client.get.await_count == 1


@pytest.mark.asyncio
async def test_get_minutes_by_date_batches_until_market_open(monkeypatch):
    batch1 = [
        {
            "stck_cntg_hour": f"15{m:02d}00",
            "stck_prpr": "100",
            "stck_oprc": "100",
            "stck_hgpr": "100",
            "stck_lwpr": "100",
            "cntg_vol": "10",
        }
        for m in range(30, 0, -1)
    ]
    batch2 = [
        {
            "stck_cntg_hour": "090000",
            "stck_prpr": "100",
            "stck_oprc": "100",
            "stck_hgpr": "100",
            "stck_lwpr": "100",
            "cntg_vol": "10",
        }
    ]
    kis = KisDomesticStock.__new__(KisDomesticStock)
    client = AsyncMock()
    client.get = AsyncMock(side_effect=[{"output2": batch1}, {"output2": batch2}])
    kis._client = client

    result = await kis.get_minutes_by_date("005930", "20260518")
    assert result
    assert result == sorted(result, key=lambda m: m.time)
    assert client.get.await_count == 2
    # KIS inquire-time-dailychartprice 는 fid_fake_tick_incu_yn 필드가 없으면 거부한다.
    first_params = client.get.await_args_list[0].kwargs["params"]
    assert "fid_fake_tick_incu_yn" in first_params
