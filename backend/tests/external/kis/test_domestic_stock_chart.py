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
