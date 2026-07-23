"""재무·주식총수·배당 백필 워커 테스트."""

import pytest
from sqlalchemy import select

from app.domains.fundamental.models import Dividend, FinancialStatement, FundamentalRatio
from app.domains.fundamental.repositories import FundamentalRepository
from app.external.dart.fundamentals import DartQuotaExceededError, FinStmtLine, parse_statement_lines
from app.external.dart.rate_limit import DartCircuitOpenError
from app.worker.fundamental.financials_backfill import (
    _default_rcept_dt,
    backfill_one,
    backfill_universe,
)
from tests.worker.fundamental.conftest import LogRecorder


def test_default_rcept_dt_conservative_disclosure_lag():
    assert _default_rcept_dt("2023", "11011") == "20240401"  # 사업보고서: 다음해 4/1
    assert _default_rcept_dt("2023", "11012") == "20230815"  # 반기
    assert _default_rcept_dt("2023", "11013") == "20230515"  # 1분기
    assert _default_rcept_dt("2023", "11014") == "20231115"  # 3분기


class _FakeDart:
    """정상 응답 fake. sj_div/account_id 중복 없이 단일 세트."""

    async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
        return (
            [
                FinStmtLine(account_id="a", account_nm="당기순이익", sj_div="IS", thstrm_amount=80),
                FinStmtLine(account_id="b", account_nm="자본총계", sj_div="BS", thstrm_amount=800),
            ],
            "CFS",
            "000",
        )

    async def fetch_shares_outstanding(self, corp_code, bsns_year, reprt_code):
        return 10

    async def fetch_dividend(self, corp_code, bsns_year, reprt_code):
        return {"dps": 500, "total_dividend": 5000, "payout_ratio": 30.0}


@pytest.mark.asyncio
async def test_backfill_one_persists_statement_and_ratio(db_session):
    ok = await backfill_one(_FakeDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    repo = FundamentalRepository(db_session)
    ratio = await repo.get_latest_ratio_asof("005930", "20240401")
    assert ratio is not None
    assert round(ratio.roe, 4) == 0.1  # 80/800
    assert ratio.shares_outstanding == 10


@pytest.mark.asyncio
async def test_backfill_one_returns_false_when_no_lines(db_session):
    class _EmptyDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            return [], "", "013"

    ok = await backfill_one(_EmptyDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is False


@pytest.mark.asyncio
async def test_backfill_one_dedupes_duplicate_lines_from_dart(db_session):
    """DART 응답이 (sj_div, account_id) 중복 라인을 반환해도 unique 제약 위반 없이 처리된다."""

    class _DupDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            return (
                [
                    FinStmtLine(account_id="a", account_nm="당기순이익", sj_div="IS", thstrm_amount=80),
                    FinStmtLine(account_id="a", account_nm="당기순이익", sj_div="IS", thstrm_amount=80),
                    FinStmtLine(account_id="b", account_nm="자본총계", sj_div="BS", thstrm_amount=800),
                ],
                "CFS",
                "000",
            )

    ok = await backfill_one(_DupDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    repo = FundamentalRepository(db_session)
    ratio = await repo.get_latest_ratio_asof("005930", "20240401")
    assert ratio is not None
    assert round(ratio.roe, 4) == 0.1


@pytest.mark.asyncio
async def test_backfill_one_persists_dividend_only_for_annual_report(db_session):
    ok = await backfill_one(_FakeDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    div = (await db_session.execute(select(Dividend).where(Dividend.stock_code == "005930"))).scalar_one_or_none()
    assert div is not None
    assert div.dps == 500
    assert div.rcept_dt == "20240401"


@pytest.mark.asyncio
async def test_backfill_one_skips_dividend_fetch_for_non_annual_report(db_session):
    class _DividendCalledDart(_FakeDart):
        async def fetch_dividend(self, corp_code, bsns_year, reprt_code):
            raise AssertionError("11011 이 아닌 보고서에서 배당 조회가 호출되면 안 된다")

    ok = await backfill_one(_DividendCalledDart(), db_session, "005930", "C1", "2023", "11013")
    assert ok is True

    div = (await db_session.execute(select(Dividend).where(Dividend.stock_code == "005930"))).scalar_one_or_none()
    assert div is None


@pytest.mark.asyncio
async def test_backfill_universe_isolates_failures_and_persists_successes(db_session):
    """한 종목이 매 호출마다 실패해도(rollback) 다른 종목의 백필은 정상 커밋된다."""

    class _MixedDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            if corp_code == "FAIL":
                raise RuntimeError("DART 장애 시뮬레이션")
            return await super().fetch_statement_lines(corp_code, bsns_year, reprt_code)

    universe = [
        {"stock_code": "999999", "corp_code": "FAIL"},
        {"stock_code": "005930", "corp_code": "C1"},
    ]
    completed = await backfill_universe(_MixedDart(), db_session, universe, ["2023"], throttle_sec=0)
    assert completed is True  # 개별 종목 실패는 흡수하고 정상 완료로 보고해야 한다

    failed = (
        (await db_session.execute(select(FundamentalRatio).where(FundamentalRatio.stock_code == "999999")))
        .scalars()
        .all()
    )
    assert failed == []

    ok_rows = (
        (await db_session.execute(select(FundamentalRatio).where(FundamentalRatio.stock_code == "005930")))
        .scalars()
        .all()
    )
    assert len(ok_rows) == 4  # REPRT_CODES 4종 전부 커밋됨


@pytest.mark.asyncio
async def test_backfill_universe_rolls_back_partial_writes_from_failed_unit(db_session, monkeypatch):
    """실패가 DB flush *이후*(배당 조회 단계)에 터지면, 그 유닛의 부분쓰기가 rollback 으로 폐기된다.

    backfill_one 은 사업보고서(11011)에서 statement/ratio 를 flush 한 뒤 배당을 조회한다.
    여기서 예외가 나면 rollback 없이는 flush 된 부분쓰기가 세션에 남아 다음 성공 유닛의
    commit 에 묻어가 커밋된다(부분 데이터 누출). REPRT_CODES 를 11011 하나로 고정해
    두 종목×1개 유닛씩만 처리되도록 결정적으로 만든다.
    """
    monkeypatch.setattr("app.worker.fundamental.financials_backfill.REPRT_CODES", ["11011"])

    class _DividendFailsForOneStock(_FakeDart):
        async def fetch_dividend(self, corp_code, bsns_year, reprt_code):
            if corp_code == "FAIL":
                raise RuntimeError("boom")
            return await super().fetch_dividend(corp_code, bsns_year, reprt_code)

    universe = [
        {"stock_code": "000001", "corp_code": "FAIL"},
        {"stock_code": "000002", "corp_code": "C2"},
    ]
    await backfill_universe(_DividendFailsForOneStock(), db_session, universe, ["2023"], throttle_sec=0)

    failed_statements = (
        (await db_session.execute(select(FinancialStatement).where(FinancialStatement.stock_code == "000001")))
        .scalars()
        .all()
    )
    assert failed_statements == []

    failed_ratios = (
        (await db_session.execute(select(FundamentalRatio).where(FundamentalRatio.stock_code == "000001")))
        .scalars()
        .all()
    )
    assert failed_ratios == []

    ok_statements = (
        (await db_session.execute(select(FinancialStatement).where(FinancialStatement.stock_code == "000002")))
        .scalars()
        .all()
    )
    assert len(ok_statements) == 2  # IS + BS 라인

    ok_ratio = (
        (await db_session.execute(select(FundamentalRatio).where(FundamentalRatio.stock_code == "000002")))
        .scalars()
        .one_or_none()
    )
    assert ok_ratio is not None


def _dart_with_rcept(rcept_no: str):
    class _Dart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            lines, fs_div, status = await super().fetch_statement_lines(corp_code, bsns_year, reprt_code)
            return [line.model_copy(update={"rcept_no": rcept_no}) for line in lines], fs_div, status

    return _Dart()


@pytest.mark.asyncio
async def test_backfill_one_uses_actual_filing_date_when_later_than_default(db_session):
    """지연 공시(4/1 이후 접수)는 응답의 실제 접수일을 써야 룩어헤드가 없다."""
    ok = await backfill_one(_dart_with_rcept("20240515000123"), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    row = (
        (await db_session.execute(select(FinancialStatement).where(FinancialStatement.stock_code == "005930")))
        .scalars()
        .first()
    )
    assert row.rcept_dt == "20240515"  # 기본값 20240401 이 아니라 실제 접수일
    assert row.rcept_no == "20240515000123"  # 원공시 번호 보존 (재백필 시 정정 근거)

    ratio = (
        await db_session.execute(select(FundamentalRatio).where(FundamentalRatio.stock_code == "005930"))
    ).scalar_one()
    assert ratio.rcept_dt == "20240515"

    div = (await db_session.execute(select(Dividend).where(Dividend.stock_code == "005930"))).scalar_one()
    assert div.rcept_dt == "20240515"


@pytest.mark.asyncio
async def test_backfill_one_floors_filing_date_at_conservative_default(db_session):
    """응답 접수일이 보수적 기본값보다 이르면 기본값을 하한으로 유지한다(안전측)."""
    ok = await backfill_one(_dart_with_rcept("20240210000123"), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    row = (
        (await db_session.execute(select(FinancialStatement).where(FinancialStatement.stock_code == "005930")))
        .scalars()
        .first()
    )
    assert row.rcept_dt == "20240401"
    assert row.rcept_no == "20240210000123"


@pytest.mark.asyncio
async def test_backfill_one_falls_back_to_default_when_rcept_no_missing(db_session):
    ok = await backfill_one(_FakeDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True

    row = (
        (await db_session.execute(select(FinancialStatement).where(FinancialStatement.stock_code == "005930")))
        .scalars()
        .first()
    )
    assert row.rcept_dt == "20240401"
    assert row.rcept_no == ""


@pytest.mark.asyncio
async def test_backfill_one_keeps_every_non_standard_account_line(db_session):
    """'-표준계정코드 미사용-' 계정들이 한 키로 뭉개져 _dedupe_lines 에서 유실되면 안 된다."""
    payload = {
        "status": "000",
        "list": [
            {
                "rcept_no": "20240401000001",
                "account_id": "-표준계정코드 미사용-",
                "account_nm": "기타포괄손익",
                "sj_div": "IS",
                "ord": "7",
                "thstrm_amount": "100",
            },
            {
                "rcept_no": "20240401000001",
                "account_id": "-표준계정코드 미사용-",
                "account_nm": "기타영업외수익",
                "sj_div": "IS",
                "ord": "8",
                "thstrm_amount": "200",
            },
        ],
    }

    class _NonStandardDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            return parse_statement_lines(payload), "CFS", "000"

    assert await backfill_one(_NonStandardDart(), db_session, "005930", "C1", "2023", "11011") is True

    rows = (
        (await db_session.execute(select(FinancialStatement).where(FinancialStatement.stock_code == "005930")))
        .scalars()
        .all()
    )
    assert sorted(r.account_nm for r in rows) == ["기타영업외수익", "기타포괄손익"]


@pytest.mark.asyncio
async def test_backfill_one_fetches_shares_only_for_annual_report(db_session):
    """DART 호출 예산 절감: 분기/반기는 주식총수를 조회하지 않는다(eps/bps=None 허용)."""
    calls = []

    class _CountingDart(_FakeDart):
        async def fetch_shares_outstanding(self, corp_code, bsns_year, reprt_code):
            calls.append(reprt_code)
            return await super().fetch_shares_outstanding(corp_code, bsns_year, reprt_code)

    dart = _CountingDart()
    await backfill_one(dart, db_session, "005930", "C1", "2023", "11013")
    assert calls == []

    ratio = (
        await db_session.execute(
            select(FundamentalRatio).where(
                FundamentalRatio.stock_code == "005930", FundamentalRatio.reprt_code == "11013"
            )
        )
    ).scalar_one()
    assert ratio.shares_outstanding is None
    assert ratio.eps is None and ratio.bps is None
    assert ratio.roe is not None  # 가격/주식수 무관 지표는 정상 산출

    await backfill_one(dart, db_session, "005930", "C1", "2023", "11011")
    assert calls == ["11011"]


@pytest.mark.asyncio
async def test_backfill_one_logs_skip_reason_distinguishing_no_data_from_api_failure(db_session, monkeypatch):
    recorder = LogRecorder()
    monkeypatch.setattr("app.worker.fundamental.financials_backfill.logger", recorder)

    class _NoDataDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            return [], "", "013"

    class _ApiFailedDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            return [], "", ""

    await backfill_one(_NoDataDart(), db_session, "005930", "C1", "2023", "11011")
    await backfill_one(_ApiFailedDart(), db_session, "005930", "C1", "2023", "11011")

    skips = [kw for _, event, kw in recorder.events if event == "재무 백필 스킵"]
    assert len(skips) == 2
    assert all(kw["stock_code"] == "005930" and kw["bsns_year"] == "2023" for kw in skips)
    assert all(kw["reprt_code"] == "11011" for kw in skips)
    assert skips[0]["reason"] != skips[1]["reason"]  # 보고서 없음 vs API 실패 구분
    assert "013" in skips[0]["reason"]


@pytest.mark.asyncio
async def test_backfill_universe_skips_already_persisted_units(db_session, monkeypatch):
    """day2 재실행 시 day1 에 이미 적재된 유닛은 DART 호출 없이 skip 해야 할당량을 아끼고 수렴한다."""
    monkeypatch.setattr("app.worker.fundamental.financials_backfill.REPRT_CODES", ["11011", "11012"])

    # day1: 005930/2023/11011 을 미리 적재해둔다
    ok = await backfill_one(_FakeDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True
    await db_session.commit()

    class _CountingDart(_FakeDart):
        def __init__(self) -> None:
            self.calls: list[tuple[str, str, str]] = []

        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            self.calls.append((corp_code, bsns_year, reprt_code))
            return await super().fetch_statement_lines(corp_code, bsns_year, reprt_code)

    dart = _CountingDart()
    universe = [{"stock_code": "005930", "corp_code": "C1"}]
    completed = await backfill_universe(dart, db_session, universe, ["2023"], throttle_sec=0)

    assert completed is True
    assert ("C1", "2023", "11011") not in dart.calls  # 이미 적재된 유닛은 DART 호출 없이 skip
    assert ("C1", "2023", "11012") in dart.calls  # 새 유닛은 정상 호출


@pytest.mark.asyncio
async def test_backfill_universe_aborts_immediately_on_dart_quota_exhaustion(db_session, monkeypatch):
    """한도 초과는 루프를 계속 태우지 않고 error 로그와 함께 전체 중단한다."""
    recorder = LogRecorder()
    monkeypatch.setattr("app.worker.fundamental.financials_backfill.logger", recorder)
    calls = []

    class _QuotaDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            calls.append((corp_code, bsns_year, reprt_code))
            raise DartQuotaExceededError("fnlttSinglAcntAll status=020")

    universe = [{"stock_code": "000001", "corp_code": "C1"}, {"stock_code": "000002", "corp_code": "C2"}]
    completed = await backfill_universe(_QuotaDart(), db_session, universe, ["2022", "2023"], throttle_sec=0)

    assert len(calls) == 1  # 첫 한도 초과에서 즉시 중단 (2종목×2연도×4보고서=16회가 아님)
    assert [event for level, event, _ in recorder.events if level == "error"] == ["DART 호출 한도 초과 — 백필 중단"]
    assert completed is False  # 호출자(main)가 후속 단계를 건너뛰도록 신호해야 한다


@pytest.mark.asyncio
async def test_backfill_universe_aborts_immediately_on_dart_circuit_open(db_session, monkeypatch):
    """서킷 브레이커 오픈(IP 차단 의심)도 한도 초과와 동일하게 루프를 계속 태우지 않고 즉시 전체 중단한다."""
    recorder = LogRecorder()
    monkeypatch.setattr("app.worker.fundamental.financials_backfill.logger", recorder)
    calls = []

    class _CircuitOpenDart(_FakeDart):
        async def fetch_statement_lines(self, corp_code, bsns_year, reprt_code):
            calls.append((corp_code, bsns_year, reprt_code))
            raise DartCircuitOpenError("DART 서킷 오픈")

    universe = [{"stock_code": "000001", "corp_code": "C1"}, {"stock_code": "000002", "corp_code": "C2"}]
    completed = await backfill_universe(_CircuitOpenDart(), db_session, universe, ["2022", "2023"], throttle_sec=0)

    assert len(calls) == 1  # 첫 서킷 오픈에서 즉시 중단
    assert [event for level, event, _ in recorder.events if level == "error"] == [
        "DART 서킷 오픈 — IP 차단 의심, 백필 중단"
    ]
    assert completed is False
