import pytest
from sqlalchemy import select

from app.domains.fundamental.models import FundamentalUniverse
from app.external.dart.fundamentals import DartFundamentalsClient, DartQuotaExceededError, FinStmtLine
from app.external.dart.rate_limit import DartCircuitOpenError
from app.worker.fundamental.static_universe import build_static_universe, rank_by_size
from tests.worker.fundamental.conftest import LogRecorder


def test_rank_by_size_ranks_desc_and_caps_at_top_n():
    sizes = {"005930": 5_000_000, "000660": 3_000_000, "035720": 1_000_000}
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3"}
    result = rank_by_size(sizes, corp_map, names={}, top_n=2)
    assert [r["stock_code"] for r in result] == ["005930", "000660"]
    assert result[0]["corp_code"] == "C1"


def test_rank_by_size_breaks_ties_by_stock_code_asc():
    sizes = {"000660": 1_000_000, "005930": 1_000_000, "035720": 1_000_000}
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3"}
    result = rank_by_size(sizes, corp_map, names={}, top_n=10)
    assert [r["stock_code"] for r in result] == ["000660", "005930", "035720"]


def test_rank_by_size_skips_missing_corp_map_and_nonpositive_sizes():
    sizes = {"005930": 5_000_000, "999999": 9_999_999, "000660": 0, "035720": -100, "051910": None}
    corp_map = {"005930": "C1", "000660": "C2", "035720": "C3", "051910": "C4"}  # 999999 missing from corp_map
    result = rank_by_size(sizes, corp_map, names={}, top_n=10)
    assert [r["stock_code"] for r in result] == ["005930"]


def test_rank_by_size_market_cap_oku_none_and_name_populated():
    sizes = {"005930": 5_000_000, "000660": 3_000_000}
    corp_map = {"005930": "C1", "000660": "C2"}
    names = {"005930": "삼성전자"}  # 000660 이름 미확인
    result = rank_by_size(sizes, corp_map, names=names, top_n=10)
    assert result[0]["market_cap_oku"] is None
    assert result[0]["name"] == "삼성전자"
    assert result[1]["market_cap_oku"] is None
    assert result[1]["name"] is None
    assert result[0]["market"] is None


class _CircuitOpenDart:
    """모든 fetch_statement_lines 호출이 서킷 오픈으로 즉시 실패하는 fake."""

    def __init__(self, corp_map: dict[str, str]) -> None:
        self._corp_map = corp_map
        self.calls: list[str] = []

    async def fetch_corp_code_map(self) -> dict[str, str]:
        return self._corp_map

    async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
        self.calls.append(corp_code)
        raise DartCircuitOpenError("서킷 오픈 — DART IP 차단 의심")


@pytest.mark.asyncio
async def test_build_static_universe_aborts_on_circuit_open_without_looping_all_companies(db_session, monkeypatch):
    """DartCircuitOpenError 는 일반 except Exception 에 흡수되지 말고 전체 빌드를 즉시 중단해야 한다."""
    recorder = LogRecorder()
    monkeypatch.setattr("app.worker.fundamental.static_universe.logger", recorder)

    corp_map = {f"00000{i}": f"C{i}" for i in range(5)}
    dart = _CircuitOpenDart(corp_map)

    inserted = await build_static_universe(dart, db_session, base_year="2023", top_n=10, concurrency=1)

    assert inserted == 0
    assert len(dart.calls) == 1  # 전체 5종목을 돌지 않고 서킷 오픈에서 즉시 중단
    assert (await db_session.execute(select(FundamentalUniverse))).scalars().all() == []
    errors = [event for level, event, _ in recorder.events if level == "error"]
    assert any("서킷" in event or "차단" in event for event in errors)


class _CircuitAfterThirdCompanyClient(DartFundamentalsClient):
    """전송계층(_get_json)만 대체하고 fetch_statement_lines 는 실제 구현을 그대로 태운다.

    fetch_statement_lines 가 서킷 오픈을 삼켜 빈 결과로 흘리면(회귀) 워커가
    50개 종목을 전부 순회하게 된다 — 실제 클라이언트 메서드가 재전파하는지까지
    검증하는 종단 테스트다(위 _CircuitOpenDart 테스트는 fetch_statement_lines
    자체를 대역으로 바꿔치기해 클라이언트 내부 흡수 버그를 못 잡는다).
    """

    def __init__(self, corp_map: dict[str, str]) -> None:
        super().__init__(api_key="k")
        self._corp_map = corp_map
        self.calls: list[str] = []
        self._seen: set[str] = set()

    async def fetch_corp_code_map(self) -> dict[str, str]:
        return self._corp_map

    async def _get_json(self, path: str, params: dict) -> dict:
        corp_code = params["corp_code"]
        self.calls.append(corp_code)
        self._seen.add(corp_code)
        if len(self._seen) >= 3:
            raise DartCircuitOpenError("서킷 오픈 — DART IP 차단 의심")
        return {
            "status": "000",
            "list": [
                {"account_id": "ifrs-full_Revenue", "account_nm": "매출액", "sj_div": "IS", "thstrm_amount": "1000"},
            ],
        }


@pytest.mark.asyncio
async def test_build_static_universe_end_to_end_client_propagates_circuit_open(db_session):
    """실제 DartFundamentalsClient.fetch_statement_lines 를 태워, 3번째 종목에서
    서킷이 열리면 나머지 47개 종목을 돌지 않고 즉시 중단하는지 종단으로 검증한다."""
    corp_map = {f"{i:06d}": f"C{i}" for i in range(50)}
    dart = _CircuitAfterThirdCompanyClient(corp_map)

    inserted = await build_static_universe(dart, db_session, base_year="2023", top_n=10, concurrency=1)

    assert inserted == 0
    assert len(dart.calls) <= 5  # 50종목 전부 돌면 안 됨 — 3번째 종목에서 즉시 중단
    assert (await db_session.execute(select(FundamentalUniverse))).scalars().all() == []


class _QuotaExceededOnThirdCompanyDart:
    """3번째 종목의 fetch_statement_lines 에서 DartQuotaExceededError 를 던지는 fake.

    DART 는 한도초과에도 HTTP 200 을 반환해 record_success() 가 돌고 서킷은 절대
    열리지 않는다 — 이 예외를 일반 except Exception 이 흡수하면 나머지 47종목을
    전부 두드리게 된다(2026-07-23 사고 재현).
    """

    def __init__(self, corp_map: dict[str, str]) -> None:
        self._corp_map = corp_map
        self.calls: list[str] = []

    async def fetch_corp_code_map(self) -> dict[str, str]:
        return self._corp_map

    async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
        self.calls.append(corp_code)
        if len(self.calls) == 3:
            raise DartQuotaExceededError("사용한도를 초과하였습니다.")
        return (
            [FinStmtLine(account_id="rev", account_nm="매출액", sj_div="IS", thstrm_amount=1000)],
            "CFS",
            "000",
        )


@pytest.mark.asyncio
async def test_build_static_universe_aborts_on_quota_exceeded_without_looping_all_companies(db_session):
    """DartQuotaExceededError 도 DartCircuitOpenError 와 동일하게 즉시 전체 빌드를 중단해야 한다."""
    corp_map = {f"{i:06d}": f"C{i}" for i in range(50)}
    dart = _QuotaExceededOnThirdCompanyDart(corp_map)

    inserted = await build_static_universe(dart, db_session, base_year="2023", top_n=10, concurrency=1)

    assert inserted == 0
    assert len(dart.calls) <= 5  # 50종목 전부 돌면 안 됨 — 3번째 종목에서 즉시 중단
    assert (await db_session.execute(select(FundamentalUniverse))).scalars().all() == []
