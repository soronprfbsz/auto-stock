"""KisDomesticStock.get_index_daily_range 페이지네이션 단위 테스트.

index daily TR은 한 호출에 최대 50건(최근일자 우선)만 반환하므로 end 를 거슬러
여러 페이지를 누적해야 한다. (회귀 가드: 'len<100' 조기 종료 버그 재발 방지.)
"""

from types import SimpleNamespace

import pytest

from app.external.kis.domestic_stock import KisDomesticStock


def _row(date: str, close: float):
    return {
        "stck_bsop_date": date,
        "bstp_nmix_prpr": str(close),
        "bstp_nmix_oprc": str(close - 1),
        "bstp_nmix_hgpr": str(close + 2),
        "bstp_nmix_lwpr": str(close - 2),
        "acml_vol": "1000",
    }


class FakeRest:
    """fid_input_date_2(cursor) 호출마다 순차 페이지를 반환하는 가짜 REST 클라이언트."""

    def __init__(self, pages):
        self.auth = SimpleNamespace(account_no="x")
        self.pages = pages
        self.cursors: list[str] = []

    async def get(self, path, key, params):
        self.cursors.append(params["fid_input_date_2"])
        idx = len(self.cursors) - 1
        out2 = self.pages[idx] if idx < len(self.pages) else []
        return {"output2": out2}


@pytest.mark.asyncio
async def test_paginates_back_until_start_50_per_call():
    # 한 호출 50건 캡을 모사: 2건씩 3페이지로 과거를 향해 진행
    pages = [
        [_row("20251201", 100.0), _row("20251202", 101.0)],
        [_row("20250602", 90.0), _row("20250603", 91.0)],
        [_row("20250601", 89.0)],
    ]
    rest = FakeRest(pages)
    stock = KisDomesticStock(rest)

    bars = await stock.get_index_daily_range("0001", "20250601", "20260101")

    # 3페이지 전부 누적(5건), 오름차순 정렬
    assert [b.date for b in bars] == [
        "20250601",
        "20250602",
        "20250603",
        "20251201",
        "20251202",
    ]
    # 종가/OHLC 매핑 확인
    last = bars[-1]
    assert last.close == 101.0 and last.open == 100.0 and last.high == 103.0 and last.low == 99.0
    # 첫 호출 cursor=end_date, 이후 earliest-1로 당겨짐
    assert rest.cursors[0] == "20260101"
    assert rest.cursors[1] == "20251130"  # 20251201 - 1d
    # earliest(20250601) <= effective_start(20250601) 도달 후 종료 — 3회만 호출
    assert len(rest.cursors) == 3


@pytest.mark.asyncio
async def test_empty_first_page_returns_empty():
    rest = FakeRest([[]])
    stock = KisDomesticStock(rest)
    bars = await stock.get_index_daily_range("0001", "20250601", "20260101")
    assert bars == []
