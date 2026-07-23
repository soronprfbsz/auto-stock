import pytest

from app.external.kis.domestic_stock import KisDomesticStock


class _FakeAuth:
    account_no = "00000000-01"


class _FakeRestClient:
    def __init__(self, pages):
        self._pages = pages
        self.calls = []
        self.auth = _FakeAuth()

    async def get(self, path, name, params=None):
        self.calls.append(params)
        # cursor_end(fid_input_date_2) 기준으로 페이지 반환
        return self._pages.pop(0)


@pytest.mark.asyncio
async def test_get_monthly_prices_requests_month_period_and_adjusted():
    page = {
        "output2": [
            {
                "stck_bsop_date": "20240131",
                "stck_clpr": "70000",
                "stck_oprc": "69000",
                "stck_hgpr": "71000",
                "stck_lwpr": "68000",
                "acml_vol": "1000",
            },
        ]
    }
    fake = _FakeRestClient([page])
    svc = KisDomesticStock(fake)
    bars = await svc.get_monthly_prices("005930", "20240101", "20240131")
    assert fake.calls[0]["fid_period_div_code"] == "M"
    # 수정주가 요청 플래그가 설정되어야 함(값은 Step 3에서 확정)
    assert "fid_org_adj_prc" in fake.calls[0]
    assert bars[0].date == "20240131"
    assert bars[0].close_price == 70000


@pytest.mark.asyncio
async def test_get_monthly_prices_paginates_beyond_100():
    older = {"output2": [{"stck_bsop_date": f"2015{m:02d}28", "stck_clpr": "100"} for m in range(1, 13)] * 9}
    # 108건 → 100건 이상이라 2페이지째 요청
    page1 = {"output2": older["output2"][:100]}
    page2 = {"output2": older["output2"][100:]}
    fake = _FakeRestClient([page1, page2])
    svc = KisDomesticStock(fake)
    bars = await svc.get_monthly_prices("005930", "20150101", "20240101")
    assert len(fake.calls) == 2  # 페이지네이션 발생
    assert bars == sorted(bars, key=lambda b: b.date)

    # 커서 계산 고정: 다음 페이지는 1페이지 최소일 - 1일부터 조회한다.
    # (하루를 더 빼면 그 달이 통째로 유실되고, 빼지 않으면 경계 달이 두 페이지에 중복돼
    #  upsert_monthly_prices 의 ym 중복 처리에 의존하게 된다.)
    earliest_page1 = min(item["stck_bsop_date"] for item in page1["output2"])
    assert earliest_page1 == "20150128"
    assert fake.calls[1]["fid_input_date_2"] == "20150127"
    assert fake.calls[1]["fid_input_date_1"] == "20150101"  # 시작일은 고정
