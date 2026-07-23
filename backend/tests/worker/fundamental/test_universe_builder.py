import pytest
from sqlalchemy import select

from app.domains.fundamental.models import FundamentalUniverse
from app.external.kis.models import StockPrice
from app.worker.fundamental.universe_builder import build_universe, select_universe
from tests.worker.fundamental.conftest import LogRecorder


def test_select_universe_ranks_by_market_cap_desc_and_caps_top_n():
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3"}
    caps = {"005930": 5_000_000, "000660": 3_000_000, "035720": 1_000_000}
    result = select_universe(corp_map, caps, top_n=2)
    assert [r["stock_code"] for r in result] == ["005930", "000660"]
    assert result[0]["corp_code"] == "C1"
    assert result[0]["market_cap_oku"] == 5_000_000


def test_select_universe_skips_stocks_without_corp_code_or_cap():
    corp_map = {"005930": "C1"}
    caps = {"005930": 5_000_000, "999999": 9_999_999}  # 999999 는 corp_map 에 없음
    result = select_universe(corp_map, caps, top_n=10)
    assert [r["stock_code"] for r in result] == ["005930"]


def test_select_universe_populates_name_when_lookup_returned_one():
    corp_map = {"005930": "C1", "000660": "C2"}
    caps = {"005930": 5_000_000, "000660": 3_000_000}
    names = {"005930": "삼성전자"}  # 000660 은 종목명 미확인(real 모드 빈값)
    result = select_universe(corp_map, caps, top_n=10, names=names)
    assert result[0]["name"] == "삼성전자"
    assert result[1]["name"] is None


class _FakeDart:
    def __init__(self, corp_map):
        self._corp_map = corp_map

    async def fetch_corp_code_map(self):
        return self._corp_map


class _FakeKis:
    def __init__(self, prices):
        self._prices = prices

    async def get_price(self, code):
        price = self._prices.get(code)
        if price is None:
            raise RuntimeError("KIS 조회 실패")
        return price


def _price(code, cap, name=""):
    return StockPrice(stock_code=code, stock_name=name, market_cap_oku=cap)


@pytest.mark.asyncio
async def test_build_universe_persists_and_logs_success_rate(db_session, monkeypatch):
    recorder = LogRecorder()
    monkeypatch.setattr("app.worker.fundamental.universe_builder.logger", recorder)
    corp_map = {"005930": "C1", "000660": "C2"}
    kis = _FakeKis({"005930": _price("005930", 5_000_000, "삼성전자"), "000660": _price("000660", 3_000_000)})

    inserted = await build_universe(_FakeDart(corp_map), kis, db_session, top_n=10)
    assert inserted == 2

    rows = (await db_session.execute(select(FundamentalUniverse))).scalars().all()
    assert {r.stock_code: r.name for r in rows} == {"005930": "삼성전자", "000660": None}

    rates = [kw["success_rate"] for level, event, kw in recorder.events if event == "유니버스 시총 조회 성공률"]
    assert rates == [1.0]


@pytest.mark.asyncio
async def test_build_universe_aborts_when_success_rate_below_half(db_session, monkeypatch):
    """부분 실패한 조회로 만든 '시총 상위 300'은 왜곡된 앵커라 적재하면 안 된다."""
    recorder = LogRecorder()
    monkeypatch.setattr("app.worker.fundamental.universe_builder.logger", recorder)
    corp_map = {f"00000{i}": f"C{i}" for i in range(6)}  # 6종목
    kis = _FakeKis({"000000": _price("000000", 100), "000001": _price("000001", 90)})  # 2/6 = 0.33

    inserted = await build_universe(_FakeDart(corp_map), kis, db_session, top_n=10)
    assert inserted == 0
    assert (await db_session.execute(select(FundamentalUniverse))).scalars().all() == []
    errors = [event for level, event, _ in recorder.events if level == "error"]
    assert errors == ["유니버스 시총 조회 성공률 미달 — 중단"]


@pytest.mark.asyncio
async def test_build_universe_aborts_when_corp_map_empty(db_session, monkeypatch):
    recorder = LogRecorder()
    monkeypatch.setattr("app.worker.fundamental.universe_builder.logger", recorder)

    inserted = await build_universe(_FakeDart({}), _FakeKis({}), db_session, top_n=10)
    assert inserted == 0
    assert [level for level, _, _ in recorder.events if level == "error"] == ["error"]
