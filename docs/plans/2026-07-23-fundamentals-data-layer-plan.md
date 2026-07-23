# Phase 0 펀더멘털 데이터 레이어 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** DART 재무제표·주식총수·배당과 KIS 월봉 가격을 point-in-time으로 수집·저장하는 데이터 레이어를 구축해, 장기 가치+퀄리티 전략의 룩어헤드 없는 백테스트(Phase 1)를 가능케 한다.

**Architecture:** 신규 도메인 `domains/fundamental`(모델·리포지토리) + `external/dart`·`external/kis` 클라이언트 확장(순수 파서 분리) + `worker/fundamental` 백필 워커 4종(유니버스·재무·가격·오케스트레이터). 파싱 로직은 네트워크와 분리한 순수 함수로 두어 단위테스트한다.

**Tech Stack:** Python 3 / FastAPI 스택, SQLAlchemy(async, `Mapped`/`mapped_column`), Alembic(autogenerate), httpx(기존 클라이언트 재사용), pytest(외부 API 목킹).

## Global Constraints

- 테이블명은 **단수** snake_case (기존 `disclosure`/`trade` 관례).
- 모델: `app.common.database.Base`, UUID 문자열 PK `default=lambda: str(uuid4())`, `DateTime(timezone=True)` + `server_default=func.now()`.
- 펀더멘털·가격 테이블에 **`trading_mode` 없음**(시장 사실, real/mock 무관).
- 연결/별도: **CFS(연결) 우선, 없으면 OFS(별도) 폴백.** 사용한 값을 `fs_div`에 기록.
- **point-in-time 규율**: 모든 소비 쿼리는 `rcept_dt ≤ 기준일`, 가격은 `ym ≤ 기준일`.
- 백필은 **멱등 upsert**(중단 후 재개 가능). 원공시 우선(최초 개시본 유지).
- 외부 API(DART/KIS)는 테스트에서 **목킹**(실호출 금지).
- 의존 방향: `external/` → `common`만. `worker/` → `common`·`external`·domains models 가능.
- 커밋: 각 태스크 종료 시. 커밋 메시지 `feat(fundamental): ...` / `test(fundamental): ...`.
- 백엔드 작업 전 `cd backend && source .venv/bin/activate`.

---

## File Structure

```
backend/app/domains/fundamental/
  __init__.py                      # 신규
  models.py                        # 신규: 5개 테이블
  repositories.py                  # 신규: 멱등 upsert + point-in-time 조회
backend/app/external/dart/
  fundamentals.py                  # 신규: 순수 파서 + DartFundamentalsClient(I/O)
backend/app/external/kis/
  domestic_stock.py                # 수정: get_monthly_prices() 추가 (기존 메서드 불변)
backend/app/common/database.py     # 수정: import_models()에 fundamental.models 등록
backend/app/worker/fundamental/
  __init__.py                      # 신규
  universe_builder.py              # 신규: corpCode + 시총랭킹 → fundamental_universe
  financials_backfill.py           # 신규: 재무제표·주식총수·배당 → 3 테이블
  price_backfill.py                # 신규: KIS 월봉 → price_monthly
  backfill.py                      # 신규: 오케스트레이터 (__main__)
backend/alembic/versions/<auto>.py # 신규: 5개 테이블 create
tests/domains/fundamental/
  test_models.py                   # 신규
  test_repositories.py             # 신규
tests/external/dart/
  test_fundamentals_parse.py       # 신규
  test_fundamentals_client.py      # 신규
tests/external/kis/
  test_monthly_prices.py           # 신규
tests/worker/fundamental/
  test_universe_builder.py         # 신규
  test_financials_backfill.py      # 신규
  test_price_backfill.py           # 신규
docs/fundamental-backfill.md       # 신규: 백필 실행 방법
```

---

### Task 1: fundamental 도메인 모델 5종 + 마이그레이션

**Files:**
- Create: `backend/app/domains/fundamental/__init__.py` (빈 파일)
- Create: `backend/app/domains/fundamental/models.py`
- Modify: `backend/app/common/database.py` (import_models에 등록)
- Create: `backend/alembic/versions/<auto>.py` (autogenerate)
- Test: `tests/domains/fundamental/test_models.py`

**Interfaces:**
- Produces: 모델 클래스 `FinancialStatement`, `FundamentalRatio`, `Dividend`, `PriceMonthly`, `FundamentalUniverse` (테이블명 `financial_statement`/`fundamental_ratio`/`dividend`/`price_monthly`/`fundamental_universe`).

- [ ] **Step 1: 실패 테스트 작성** — `tests/domains/fundamental/test_models.py`

```python
from app.domains.fundamental.models import (
    Dividend,
    FinancialStatement,
    FundamentalRatio,
    FundamentalUniverse,
    PriceMonthly,
)


def test_table_names_singular():
    assert FinancialStatement.__tablename__ == "financial_statement"
    assert FundamentalRatio.__tablename__ == "fundamental_ratio"
    assert Dividend.__tablename__ == "dividend"
    assert PriceMonthly.__tablename__ == "price_monthly"
    assert FundamentalUniverse.__tablename__ == "fundamental_universe"


def test_financial_statement_unique_constraint():
    uniques = [c for c in FinancialStatement.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"]
    cols = {tuple(c.columns.keys()) for c in uniques}
    assert ("stock_code", "bsns_year", "reprt_code", "fs_div", "sj_div", "account_id") in cols


def test_fundamental_ratio_is_report_level():
    uniques = [c for c in FundamentalRatio.__table__.constraints if c.__class__.__name__ == "UniqueConstraint"]
    cols = {tuple(c.columns.keys()) for c in uniques}
    assert ("stock_code", "bsns_year", "reprt_code") in cols


def test_no_trading_mode_column():
    for model in (FinancialStatement, FundamentalRatio, Dividend, PriceMonthly, FundamentalUniverse):
        assert "trading_mode" not in model.__table__.columns
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/domains/fundamental/test_models.py -v`
Expected: FAIL — `ModuleNotFoundError: app.domains.fundamental.models`

- [ ] **Step 3: 모델 구현** — `backend/app/domains/fundamental/models.py`

```python
"""펀더멘털(재무제표·비율·배당·월봉·유니버스) SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, Float, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class FinancialStatement(Base):
    """DART fnlttSinglAcntAll 라인아이템 원천(진실의 원천)."""

    __tablename__ = "financial_statement"
    __table_args__ = (
        UniqueConstraint(
            "stock_code", "bsns_year", "reprt_code", "fs_div", "sj_div", "account_id",
            name="uq_fin_stmt_line",
        ),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    corp_code: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    bsns_year: Mapped[str] = mapped_column(String(4), nullable=False)
    reprt_code: Mapped[str] = mapped_column(String(5), nullable=False)
    fs_div: Mapped[str] = mapped_column(String(3), nullable=False)  # CFS / OFS
    sj_div: Mapped[str] = mapped_column(String(3), nullable=False)  # BS/IS/CIS/CF
    account_id: Mapped[str] = mapped_column(String(100), nullable=False)
    account_nm: Mapped[str] = mapped_column(String(200), nullable=False)
    thstrm_amount: Mapped[int | None] = mapped_column(BigInteger)
    rcept_no: Mapped[str] = mapped_column(String(40), nullable=False)
    rcept_dt: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime := __import__("sqlalchemy").DateTime(timezone=True), server_default=func.now(), nullable=False)


class FundamentalRatio(Base):
    """보고서당 1행. 가격무관 지표 + 발행주식수(PBR/PER는 조회시 가격과 계산)."""

    __tablename__ = "fundamental_ratio"
    __table_args__ = (
        UniqueConstraint("stock_code", "bsns_year", "reprt_code", name="uq_fund_ratio_report"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    bsns_year: Mapped[str] = mapped_column(String(4), nullable=False)
    reprt_code: Mapped[str] = mapped_column(String(5), nullable=False)
    fs_div: Mapped[str] = mapped_column(String(3), nullable=False)  # 사용된 선호본
    revenue: Mapped[int | None] = mapped_column(BigInteger)
    operating_income: Mapped[int | None] = mapped_column(BigInteger)
    net_income: Mapped[int | None] = mapped_column(BigInteger)
    total_equity: Mapped[int | None] = mapped_column(BigInteger)
    total_liabilities: Mapped[int | None] = mapped_column(BigInteger)
    operating_cash_flow: Mapped[int | None] = mapped_column(BigInteger)
    shares_outstanding: Mapped[int | None] = mapped_column(BigInteger)
    eps: Mapped[float | None] = mapped_column(Float)
    bps: Mapped[float | None] = mapped_column(Float)
    roe: Mapped[float | None] = mapped_column(Float)
    debt_ratio: Mapped[float | None] = mapped_column(Float)
    operating_margin: Mapped[float | None] = mapped_column(Float)
    net_margin: Mapped[float | None] = mapped_column(Float)
    rcept_dt: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(__import__("sqlalchemy").DateTime(timezone=True), server_default=func.now(), nullable=False)


class Dividend(Base):
    __tablename__ = "dividend"
    __table_args__ = (UniqueConstraint("stock_code", "bsns_year", name="uq_dividend_year"),)

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    bsns_year: Mapped[str] = mapped_column(String(4), nullable=False)
    dps: Mapped[int | None] = mapped_column(BigInteger)  # 주당 현금배당금(원)
    total_dividend: Mapped[int | None] = mapped_column(BigInteger)
    payout_ratio: Mapped[float | None] = mapped_column(Float)
    rcept_dt: Mapped[str] = mapped_column(String(8), nullable=False)
    created_at: Mapped[datetime] = mapped_column(__import__("sqlalchemy").DateTime(timezone=True), server_default=func.now(), nullable=False)


class PriceMonthly(Base):
    """KIS 월봉(수정주가). ym=YYYYMM."""

    __tablename__ = "price_monthly"
    __table_args__ = (UniqueConstraint("stock_code", "ym", name="uq_price_monthly"),)

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    ym: Mapped[str] = mapped_column(String(6), nullable=False, index=True)
    close: Mapped[int] = mapped_column(BigInteger, nullable=False)
    open: Mapped[int | None] = mapped_column(BigInteger)
    high: Mapped[int | None] = mapped_column(BigInteger)
    low: Mapped[int | None] = mapped_column(BigInteger)
    volume: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(__import__("sqlalchemy").DateTime(timezone=True), server_default=func.now(), nullable=False)


class FundamentalUniverse(Base):
    __tablename__ = "fundamental_universe"
    __table_args__ = (UniqueConstraint("stock_code", name="uq_fund_universe_stock"),)

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    corp_code: Mapped[str | None] = mapped_column(String(8))
    market: Mapped[str | None] = mapped_column(String(8))  # KOSPI/KOSDAQ, v1 best-effort
    name: Mapped[str | None] = mapped_column(String(100))
    market_cap_oku: Mapped[int | None] = mapped_column(BigInteger)  # 선정 시점 시총(억), 참고
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default="true")
    created_at: Mapped[datetime] = mapped_column(__import__("sqlalchemy").DateTime(timezone=True), server_default=func.now(), nullable=False)
```

> 구현 시 `from sqlalchemy import DateTime` 를 정식 import로 정리할 것(위 `__import__` 표기는 계획 가독성용 축약이 아니라 실제로는 상단 import에 `DateTime` 추가). disclosure 모델과 동일하게 `from sqlalchemy import BigInteger, Boolean, DateTime, Float, String, UniqueConstraint, func` 로 작성한다.

- [ ] **Step 4: 모델 등록** — `backend/app/common/database.py` 의 `import_models()` 에 추가

```python
    import app.domains.fundamental.models  # noqa: F401
```

- [ ] **Step 5: 테스트 통과 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/domains/fundamental/test_models.py -v`
Expected: PASS (4 passed)

- [ ] **Step 6: 마이그레이션 생성**

Run: `cd backend && source .venv/bin/activate && alembic revision --autogenerate -m "add fundamental data layer tables"`
Expected: `backend/alembic/versions/<slug>.py` 생성. `create_table` 5개(financial_statement/fundamental_ratio/dividend/price_monthly/fundamental_universe) 포함 확인. down_revision 이 현재 head로 자동 설정됨.

- [ ] **Step 7: 마이그레이션 검증**

생성 파일을 열어 5개 테이블·UniqueConstraint·인덱스가 맞는지 확인.
Run: `alembic upgrade head && alembic downgrade -1 && alembic upgrade head`
Expected: 오류 없이 up→down→up. (로컬/테스트 DB 대상)

- [ ] **Step 8: 커밋**

```bash
git add backend/app/domains/fundamental/ backend/app/common/database.py backend/alembic/versions/ tests/domains/fundamental/test_models.py
git commit -m "feat(fundamental): 펀더멘털 데이터 레이어 테이블 5종 + 마이그레이션"
```

---

### Task 2: DART 순수 파서 (재무제표·비율·주식총수·배당·corpCode)

**Files:**
- Create: `backend/app/external/dart/fundamentals.py`
- Test: `tests/external/dart/test_fundamentals_parse.py`

**Interfaces:**
- Produces:
  - `FinStmtLine` (pydantic): `account_id:str, account_nm:str, sj_div:str, thstrm_amount:int|None`
  - `FundamentalFigures` (pydantic): `revenue, operating_income, net_income, total_equity, total_liabilities, operating_cash_flow: int|None`
  - `parse_statement_lines(payload: dict) -> list[FinStmtLine]`
  - `extract_figures(lines: list[FinStmtLine]) -> FundamentalFigures`
  - `compute_ratios(fig: FundamentalFigures, shares: int|None) -> dict` (keys: `roe, debt_ratio, operating_margin, net_margin, eps, bps`; 각 float|None)
  - `parse_shares_outstanding(payload: dict) -> int|None`
  - `parse_dividend(payload: dict) -> dict` (keys: `dps:int|None, total_dividend:int|None, payout_ratio:float|None`)
  - `parse_corp_code_zip(content: bytes) -> dict[str,str]` (stock_code → corp_code, 상장사만)
  - `ACCOUNT_MAP: dict[str, set[str]]` (canonical → account_nm 후보 집합)

- [ ] **Step 1: 실패 테스트 작성** — `tests/external/dart/test_fundamentals_parse.py`

```python
import io
import zipfile

from app.external.dart.fundamentals import (
    FundamentalFigures,
    compute_ratios,
    extract_figures,
    parse_corp_code_zip,
    parse_dividend,
    parse_shares_outstanding,
    parse_statement_lines,
)


def _acnt_all_payload():
    return {
        "status": "000",
        "list": [
            {"account_id": "ifrs-full_Revenue", "account_nm": "매출액", "sj_div": "IS", "thstrm_amount": "1,000,000"},
            {"account_id": "dart_OperatingIncomeLoss", "account_nm": "영업이익", "sj_div": "IS", "thstrm_amount": "120,000"},
            {"account_id": "ifrs-full_ProfitLoss", "account_nm": "당기순이익", "sj_div": "IS", "thstrm_amount": "80,000"},
            {"account_id": "ifrs-full_Equity", "account_nm": "자본총계", "sj_div": "BS", "thstrm_amount": "800,000"},
            {"account_id": "ifrs-full_Liabilities", "account_nm": "부채총계", "sj_div": "BS", "thstrm_amount": "400,000"},
            {"account_id": "x", "account_nm": "영업활동현금흐름", "sj_div": "CF", "thstrm_amount": "90,000"},
        ],
    }


def test_parse_statement_lines_strips_commas():
    lines = parse_statement_lines(_acnt_all_payload())
    assert len(lines) == 6
    rev = next(l for l in lines if l.account_nm == "매출액")
    assert rev.thstrm_amount == 1_000_000


def test_parse_statement_lines_bad_status_returns_empty():
    assert parse_statement_lines({"status": "013", "message": "no data"}) == []


def test_extract_figures_maps_canonical_accounts():
    fig = extract_figures(parse_statement_lines(_acnt_all_payload()))
    assert fig.revenue == 1_000_000
    assert fig.operating_income == 120_000
    assert fig.net_income == 80_000
    assert fig.total_equity == 800_000
    assert fig.total_liabilities == 400_000
    assert fig.operating_cash_flow == 90_000


def test_compute_ratios():
    fig = FundamentalFigures(
        revenue=1_000_000, operating_income=120_000, net_income=80_000,
        total_equity=800_000, total_liabilities=400_000, operating_cash_flow=90_000,
    )
    r = compute_ratios(fig, shares=10_000)
    assert round(r["roe"], 4) == 0.1  # 80000/800000
    assert round(r["debt_ratio"], 4) == 0.5  # 400000/800000
    assert round(r["operating_margin"], 4) == 0.12
    assert round(r["net_margin"], 4) == 0.08
    assert r["eps"] == 8.0  # 80000/10000
    assert r["bps"] == 80.0  # 800000/10000


def test_compute_ratios_handles_zero_and_none():
    fig = FundamentalFigures(revenue=0, operating_income=None, net_income=80_000,
                             total_equity=0, total_liabilities=100, operating_cash_flow=None)
    r = compute_ratios(fig, shares=None)
    assert r["roe"] is None      # equity=0 → None (0 division 방지)
    assert r["operating_margin"] is None  # op_income None
    assert r["net_margin"] is None        # revenue 0
    assert r["eps"] is None               # shares None


def test_parse_shares_outstanding_common_stock():
    payload = {"status": "000", "list": [
        {"se": "보통주", "istc_totqy": "1,000,000"},
        {"se": "우선주", "istc_totqy": "50,000"},
    ]}
    assert parse_shares_outstanding(payload) == 1_000_000


def test_parse_dividend():
    payload = {"status": "000", "list": [
        {"se": "주당 현금배당금(원)", "thstrm": "500"},
        {"se": "현금배당금총액(백만원)", "thstrm": "5,000"},
        {"se": "현금배당성향(%)", "thstrm": "30.5"},
    ]}
    d = parse_dividend(payload)
    assert d["dps"] == 500
    assert d["total_dividend"] == 5_000
    assert d["payout_ratio"] == 30.5


def test_parse_corp_code_zip_listed_only():
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?><result>'
        '<list><corp_code>00126380</corp_code><corp_name>삼성전자</corp_name>'
        '<stock_code>005930</stock_code><modify_date>20240101</modify_date></list>'
        '<list><corp_code>00999999</corp_code><corp_name>비상장</corp_name>'
        '<stock_code> </stock_code><modify_date>20240101</modify_date></list>'
        '</result>'
    )
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("CORPCODE.xml", xml.encode("utf-8"))
    mapping = parse_corp_code_zip(buf.getvalue())
    assert mapping == {"005930": "00126380"}
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/external/dart/test_fundamentals_parse.py -v`
Expected: FAIL — `ModuleNotFoundError: app.external.dart.fundamentals`

- [ ] **Step 3: 파서 구현** — `backend/app/external/dart/fundamentals.py`

```python
"""DART 재무제표·주식총수·배당·corpCode 순수 파서 (네트워크 없음)."""

import io
import re
import xml.etree.ElementTree as ET
import zipfile

from pydantic import BaseModel


class FinStmtLine(BaseModel):
    account_id: str
    account_nm: str
    sj_div: str
    thstrm_amount: int | None


class FundamentalFigures(BaseModel):
    revenue: int | None = None
    operating_income: int | None = None
    net_income: int | None = None
    total_equity: int | None = None
    total_liabilities: int | None = None
    operating_cash_flow: int | None = None


# canonical 필드 → account_nm 후보(정확 일치). 한국 XBRL 계정명 변주 대응.
ACCOUNT_MAP: dict[str, set[str]] = {
    "revenue": {"매출액", "영업수익", "수익(매출액)", "매출"},
    "operating_income": {"영업이익", "영업이익(손실)"},
    "net_income": {"당기순이익", "당기순이익(손실)", "당기순이익(당기순손실)"},
    "total_equity": {"자본총계"},
    "total_liabilities": {"부채총계"},
    "operating_cash_flow": {"영업활동현금흐름", "영업활동으로인한현금흐름", "영업활동으로 인한 현금흐름"},
}


def _to_int(raw: object) -> int | None:
    if raw is None:
        return None
    s = str(raw).replace(",", "").strip()
    if not s or s in ("-", "—"):
        return None
    try:
        return int(float(s))
    except ValueError:
        return None


def _to_float(raw: object) -> float | None:
    if raw is None:
        return None
    s = str(raw).replace(",", "").strip()
    if not s or s in ("-", "—"):
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_statement_lines(payload: dict) -> list[FinStmtLine]:
    if payload.get("status") != "000":
        return []
    lines: list[FinStmtLine] = []
    for item in payload.get("list", []):
        lines.append(
            FinStmtLine(
                account_id=item.get("account_id") or item.get("account_nm", ""),
                account_nm=item.get("account_nm", ""),
                sj_div=item.get("sj_div", ""),
                thstrm_amount=_to_int(item.get("thstrm_amount")),
            )
        )
    return lines


def extract_figures(lines: list[FinStmtLine]) -> FundamentalFigures:
    result: dict[str, int | None] = {k: None for k in ACCOUNT_MAP}
    for canonical, names in ACCOUNT_MAP.items():
        for line in lines:
            if line.account_nm in names and line.thstrm_amount is not None:
                result[canonical] = line.thstrm_amount
                break
    return FundamentalFigures(**result)


def _safe_div(a: int | None, b: int | None) -> float | None:
    if a is None or b is None or b == 0:
        return None
    return a / b


def compute_ratios(fig: FundamentalFigures, shares: int | None) -> dict:
    return {
        "roe": _safe_div(fig.net_income, fig.total_equity),
        "debt_ratio": _safe_div(fig.total_liabilities, fig.total_equity),
        "operating_margin": _safe_div(fig.operating_income, fig.revenue),
        "net_margin": _safe_div(fig.net_income, fig.revenue),
        "eps": _safe_div(fig.net_income, shares),
        "bps": _safe_div(fig.total_equity, shares),
    }


def parse_shares_outstanding(payload: dict) -> int | None:
    """stockTotqySttus: 보통주 발행총수(istc_totqy)."""
    if payload.get("status") != "000":
        return None
    for item in payload.get("list", []):
        se = (item.get("se") or "").strip()
        if se.startswith("보통주"):
            return _to_int(item.get("istc_totqy"))
    return None


def parse_dividend(payload: dict) -> dict:
    """alotMatter: 주당 현금배당금 / 총액 / 배당성향."""
    out: dict[str, object] = {"dps": None, "total_dividend": None, "payout_ratio": None}
    if payload.get("status") != "000":
        return out
    for item in payload.get("list", []):
        se = (item.get("se") or "").replace(" ", "")
        val = item.get("thstrm")
        if "주당현금배당금" in se:
            out["dps"] = _to_int(val)
        elif "현금배당금총액" in se:
            out["total_dividend"] = _to_int(val)
        elif "현금배당성향" in se:
            out["payout_ratio"] = _to_float(val)
    return out


def parse_corp_code_zip(content: bytes) -> dict[str, str]:
    """corpCode.xml ZIP → {stock_code: corp_code} (상장사=stock_code 6자리만)."""
    with zipfile.ZipFile(io.BytesIO(content)) as zf:
        name = next(n for n in zf.namelist() if n.lower().endswith(".xml"))
        raw = zf.read(name)
    root = ET.fromstring(raw)
    mapping: dict[str, str] = {}
    for node in root.findall("list"):
        stock_code = (node.findtext("stock_code") or "").strip()
        corp_code = (node.findtext("corp_code") or "").strip()
        if re.fullmatch(r"\d{6}", stock_code) and corp_code:
            mapping[stock_code] = corp_code
    return mapping
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/external/dart/test_fundamentals_parse.py -v`
Expected: PASS (9 passed)

- [ ] **Step 5: 린트 + 커밋**

```bash
cd backend && ruff check app/external/dart/fundamentals.py && ruff format app/external/dart/fundamentals.py
cd .. && git add backend/app/external/dart/fundamentals.py tests/external/dart/test_fundamentals_parse.py
git commit -m "feat(fundamental): DART 재무제표·주식총수·배당·corpCode 순수 파서"
```

---

### Task 3: DART 펀더멘털 클라이언트 (I/O, CFS→OFS 폴백)

**Files:**
- Modify: `backend/app/external/dart/fundamentals.py` (클래스 추가)
- Test: `tests/external/dart/test_fundamentals_client.py`

**Interfaces:**
- Consumes: `parse_statement_lines`, `parse_shares_outstanding`, `parse_dividend`, `parse_corp_code_zip` (Task 2).
- Produces: `DartFundamentalsClient`
  - `__init__(self, api_key: str | None = None)`
  - `async fetch_statement_lines(corp_code, bsns_year, reprt_code) -> tuple[list[FinStmtLine], str]` — (lines, fs_div_used). CFS 시도 → 비면 OFS. 둘 다 비면 `([], "")`.
  - `async fetch_shares_outstanding(corp_code, bsns_year, reprt_code) -> int | None`
  - `async fetch_dividend(corp_code, bsns_year, reprt_code) -> dict`
  - `async fetch_corp_code_map() -> dict[str,str]`

- [ ] **Step 1: 실패 테스트 작성** — `tests/external/dart/test_fundamentals_client.py`

```python
import pytest

from app.external.dart.fundamentals import DartFundamentalsClient


class _FakeResp:
    def __init__(self, json_data=None, content=b""):
        self._json = json_data or {}
        self.content = content
        self.status_code = 200

    def json(self):
        return self._json

    def raise_for_status(self):
        pass


@pytest.mark.asyncio
async def test_fetch_statement_lines_falls_back_to_ofs(monkeypatch):
    calls = []

    async def fake_get_json(self, path, params):
        calls.append(params["fs_div"])
        if params["fs_div"] == "CFS":
            return {"status": "013"}  # 연결 없음
        return {"status": "000", "list": [
            {"account_id": "ifrs-full_Equity", "account_nm": "자본총계", "sj_div": "BS", "thstrm_amount": "500"},
        ]}

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    lines, fs_div = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert calls == ["CFS", "OFS"]
    assert fs_div == "OFS"
    assert lines[0].account_nm == "자본총계"


@pytest.mark.asyncio
async def test_fetch_statement_lines_prefers_cfs(monkeypatch):
    async def fake_get_json(self, path, params):
        assert params["fs_div"] == "CFS"
        return {"status": "000", "list": [
            {"account_id": "ifrs-full_Revenue", "account_nm": "매출액", "sj_div": "IS", "thstrm_amount": "1000"},
        ]}

    monkeypatch.setattr(DartFundamentalsClient, "_get_json", fake_get_json)
    client = DartFundamentalsClient(api_key="k")
    lines, fs_div = await client.fetch_statement_lines("00126380", "2023", "11011")
    assert fs_div == "CFS"
    assert lines[0].account_nm == "매출액"


@pytest.mark.asyncio
async def test_fetch_statement_lines_no_key_returns_empty():
    client = DartFundamentalsClient(api_key=None)
    lines, fs_div = await client.fetch_statement_lines("x", "2023", "11011")
    assert lines == [] and fs_div == ""
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/external/dart/test_fundamentals_client.py -v`
Expected: FAIL — `ImportError: cannot import name 'DartFundamentalsClient'`

- [ ] **Step 3: 클라이언트 구현** — `backend/app/external/dart/fundamentals.py` 하단에 추가

```python
import httpx
import structlog

from app.config import settings

logger = structlog.get_logger()

DART_BASE_URL = "https://opendart.fss.or.kr/api"


class DartFundamentalsClient:
    """DART 재무제표·주식총수·배당·corpCode 수집 (I/O)."""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or settings.dart_api_key

    async def _get_json(self, path: str, params: dict) -> dict:
        async with httpx.AsyncClient(timeout=20) as client:
            resp = await client.get(f"{DART_BASE_URL}/{path}", params={**params, "crtfc_key": self._api_key})
            resp.raise_for_status()
            return resp.json()

    async def fetch_statement_lines(
        self, corp_code: str, bsns_year: str, reprt_code: str
    ) -> tuple[list[FinStmtLine], str]:
        if not self._api_key:
            return [], ""
        for fs_div in ("CFS", "OFS"):
            try:
                payload = await self._get_json(
                    "fnlttSinglAcntAll.json",
                    {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code, "fs_div": fs_div},
                )
            except Exception as e:
                logger.warning("DART 재무제표 조회 실패", corp_code=corp_code, bsns_year=bsns_year,
                               reprt_code=reprt_code, fs_div=fs_div, error=str(e))
                continue
            lines = parse_statement_lines(payload)
            if lines:
                return lines, fs_div
        return [], ""

    async def fetch_shares_outstanding(self, corp_code: str, bsns_year: str, reprt_code: str) -> int | None:
        if not self._api_key:
            return None
        try:
            payload = await self._get_json(
                "stockTotqySttus.json",
                {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code},
            )
        except Exception as e:
            logger.warning("DART 주식총수 조회 실패", corp_code=corp_code, error=str(e))
            return None
        return parse_shares_outstanding(payload)

    async def fetch_dividend(self, corp_code: str, bsns_year: str, reprt_code: str) -> dict:
        if not self._api_key:
            return {"dps": None, "total_dividend": None, "payout_ratio": None}
        try:
            payload = await self._get_json(
                "alotMatter.json",
                {"corp_code": corp_code, "bsns_year": bsns_year, "reprt_code": reprt_code},
            )
        except Exception as e:
            logger.warning("DART 배당 조회 실패", corp_code=corp_code, error=str(e))
            return {"dps": None, "total_dividend": None, "payout_ratio": None}
        return parse_dividend(payload)

    async def fetch_corp_code_map(self) -> dict[str, str]:
        if not self._api_key:
            return {}
        try:
            async with httpx.AsyncClient(timeout=60) as client:
                resp = await client.get(f"{DART_BASE_URL}/corpCode.xml", params={"crtfc_key": self._api_key})
                resp.raise_for_status()
            return parse_corp_code_zip(resp.content)
        except Exception as e:
            logger.error("DART corpCode 조회 실패", error=str(e))
            return {}
```

> `settings.dart_api_key` 는 기존 `DartClient` 가 이미 사용(존재 확인됨). import 중복 정리: `httpx`/`structlog`/`settings` 는 파일 상단으로 이동.

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/external/dart/test_fundamentals_client.py -v`
Expected: PASS (3 passed)

- [ ] **Step 5: 커밋**

```bash
git add backend/app/external/dart/fundamentals.py tests/external/dart/test_fundamentals_client.py
git commit -m "feat(fundamental): DART 펀더멘털 클라이언트 (CFS→OFS 폴백)"
```

---

### Task 4: KIS 월봉 조회 메서드 (신규, 수정주가, 장기 페이지네이션)

**Files:**
- Modify: `backend/app/external/kis/domestic_stock.py` (`get_monthly_prices` 추가 — 기존 `get_daily_price_range` 불변)
- Test: `tests/external/kis/test_monthly_prices.py`

**Interfaces:**
- Produces: `KisDomesticStock.get_monthly_prices(self, stock_code: str, start_date: str, end_date: str) -> list[DailyPrice]` — 월봉(수정주가), `DailyPrice.date`=YYYYMMDD(월말영업일), 오름차순. 100건/호출 초과 시 `cursor_end` 를 거슬러 페이지네이션(상한 없음, 최대 60페이지 안전장치).

- [ ] **Step 1: 실패 테스트 작성** — `tests/external/kis/test_monthly_prices.py`

```python
import pytest

from app.external.kis.domestic_stock import KisDomesticStock


class _FakeRestClient:
    def __init__(self, pages):
        self._pages = pages
        self.calls = []

    async def get(self, path, name, params=None):
        self.calls.append(params)
        # cursor_end(fid_input_date_2) 기준으로 페이지 반환
        return self._pages.pop(0)


@pytest.mark.asyncio
async def test_get_monthly_prices_requests_month_period_and_adjusted():
    page = {"output2": [
        {"stck_bsop_date": "20240131", "stck_clpr": "70000", "stck_oprc": "69000",
         "stck_hgpr": "71000", "stck_lwpr": "68000", "acml_vol": "1000"},
    ]}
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
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/external/kis/test_monthly_prices.py -v`
Expected: FAIL — `AttributeError: 'KisDomesticStock' object has no attribute 'get_monthly_prices'`

- [ ] **Step 3: 메서드 구현** — `backend/app/external/kis/domestic_stock.py` 에 추가

`get_daily_price_range` 와 동일 TR(`daily_itemchartprice`)을 쓰되 (a) 2년 상한 제거, (b) `fid_period_div_code="M"`, (c) **수정주가 요청**. 수정주가 플래그(`fid_org_adj_prc`) 의미가 KIS 문서상 모호(0/1)하므로, **삼성전자 액면분할(2018-05, 50:1)** 구간으로 검증해 연속적인 계열을 주는 값을 채택한다(Step 4에서 실측).

```python
    async def get_monthly_prices(
        self, stock_code: str, start_date: str, end_date: str
    ) -> list[DailyPrice]:
        """월봉(수정주가) 조회. start/end: YYYYMMDD. 100건/호출, 상한 없이 페이지네이션.

        get_daily_price_range 와 달리 2년 상한이 없고 period=M·수정주가를 쓴다
        (라이브용 get_daily_price_range 는 변경하지 않음).
        """
        from datetime import datetime, timedelta

        merged: dict[str, DailyPrice] = {}
        cursor_end = end_date
        for _ in range(60):  # 월봉 60페이지 = 6000개월 안전장치
            params = {
                "fid_cond_mrkt_div_code": "J",
                "fid_input_iscd": stock_code,
                "fid_input_date_1": start_date,
                "fid_input_date_2": cursor_end,
                "fid_period_div_code": "M",
                "fid_org_adj_prc": "0",  # Step 4에서 수정주가 연속성 실측 후 확정
            }
            data = await self._client.get(API_PATHS["daily_itemchartprice"], "daily_itemchartprice", params=params)
            items = [i for i in data.get("output2", []) if i.get("stck_bsop_date")]
            if not items:
                break
            for item in items:
                merged[item["stck_bsop_date"]] = DailyPrice(
                    date=item.get("stck_bsop_date", ""),
                    close_price=int(item.get("stck_clpr", 0) or 0),
                    open_price=int(item.get("stck_oprc", 0) or 0),
                    high_price=int(item.get("stck_hgpr", 0) or 0),
                    low_price=int(item.get("stck_lwpr", 0) or 0),
                    volume=int(item.get("acml_vol", 0) or 0),
                )
            earliest = min(item["stck_bsop_date"] for item in items)
            if earliest <= start_date or len(items) < 100:
                break
            cursor_end = (datetime.strptime(earliest, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
        return sorted(merged.values(), key=lambda d: d.date)
```

- [ ] **Step 4: 테스트 통과 확인 + 수정주가 실측**

Run: `cd backend && source .venv/bin/activate && pytest tests/external/kis/test_monthly_prices.py -v`
Expected: PASS (2 passed)

수정주가 실측(수동, 라이브 KIS 키 필요): 삼성전자(005930) 2018-04·2018-05 월봉 종가를 `fid_org_adj_prc` 0/1 각각으로 받아, 분할(50:1) 전후가 **연속(약 250만원→5만원 점프가 없는)** 쪽을 확인해 상수 확정. 결과를 코드 주석에 기록.

- [ ] **Step 5: 커밋**

```bash
git add backend/app/external/kis/domestic_stock.py tests/external/kis/test_monthly_prices.py
git commit -m "feat(fundamental): KIS 월봉 조회(수정주가·장기 페이지네이션) 메서드 추가"
```

---

### Task 5: fundamental 리포지토리 (멱등 upsert + point-in-time 조회)

**Files:**
- Create: `backend/app/domains/fundamental/repositories.py`
- Test: `tests/domains/fundamental/test_repositories.py`

**Interfaces:**
- Consumes: Task 1 모델.
- Produces (async 함수, `session: AsyncSession` 인자):
  - `upsert_statement_lines(session, stock_code, corp_code, bsns_year, reprt_code, fs_div, rcept_no, rcept_dt, lines: list[FinStmtLine]) -> int`
  - `upsert_fundamental_ratio(session, stock_code, bsns_year, reprt_code, fs_div, rcept_dt, figures: FundamentalFigures, shares: int|None, ratios: dict) -> None`
  - `upsert_dividend(session, stock_code, bsns_year, rcept_dt, dividend: dict) -> None`
  - `upsert_monthly_prices(session, stock_code, bars: list[DailyPrice]) -> int`
  - `upsert_universe(session, entries: list[dict]) -> int` (dict: stock_code/corp_code/market/name/market_cap_oku)
  - `get_latest_ratio_asof(session, stock_code, asof: str, reprt_code="11011") -> FundamentalRatio | None` (`rcept_dt <= asof` 중 최신)

멱등: PostgreSQL `insert(...).on_conflict_do_nothing`(financial_statement/dividend/universe = 원공시 우선) / `on_conflict_do_update`(fundamental_ratio/price_monthly = 최신 반영).

- [ ] **Step 1: 실패 테스트 작성** — `tests/domains/fundamental/test_repositories.py`

기존 테스트의 async DB 픽스처(`tests/conftest.py` 의 세션 픽스처)를 재사용한다. 픽스처명은 리포지토리 구현 전 `tests/conftest.py` 를 열어 확인(예: `db_session`).

```python
import pytest

from app.domains.fundamental import repositories as repo
from app.domains.fundamental.models import FundamentalRatio
from app.external.dart.fundamentals import FinStmtLine, FundamentalFigures


@pytest.mark.asyncio
async def test_upsert_statement_lines_idempotent(db_session):
    lines = [FinStmtLine(account_id="ifrs-full_Equity", account_nm="자본총계", sj_div="BS", thstrm_amount=500)]
    n1 = await repo.upsert_statement_lines(db_session, "005930", "00126380", "2023", "11011", "CFS", "R1", "20240315", lines)
    n2 = await repo.upsert_statement_lines(db_session, "005930", "00126380", "2023", "11011", "CFS", "R1", "20240315", lines)
    assert n1 == 1
    assert n2 == 0  # 중복 삽입 없음


@pytest.mark.asyncio
async def test_get_latest_ratio_asof_respects_point_in_time(db_session):
    fig = FundamentalFigures(net_income=80, total_equity=800)
    await repo.upsert_fundamental_ratio(db_session, "005930", "2022", "11011", "CFS", "20230315", fig, 10,
                                        {"roe": 0.1, "debt_ratio": None, "operating_margin": None,
                                         "net_margin": None, "eps": 8.0, "bps": 80.0})
    await repo.upsert_fundamental_ratio(db_session, "005930", "2023", "11011", "CFS", "20240315", fig, 10,
                                        {"roe": 0.1, "debt_ratio": None, "operating_margin": None,
                                         "net_margin": None, "eps": 8.0, "bps": 80.0})
    # 2024-01-01 기준: 2023보고서(20240315)는 아직 미공시 → 2022보고서 선택
    r = await repo.get_latest_ratio_asof(db_session, "005930", "20240101")
    assert r.bsns_year == "2022"
    # 2024-06-01 기준: 2023보고서 선택
    r2 = await repo.get_latest_ratio_asof(db_session, "005930", "20240601")
    assert r2.bsns_year == "2023"
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/domains/fundamental/test_repositories.py -v`
Expected: FAIL — `ModuleNotFoundError: app.domains.fundamental.repositories`

- [ ] **Step 3: 리포지토리 구현** — `backend/app/domains/fundamental/repositories.py`

```python
"""fundamental 도메인 리포지토리: 멱등 upsert + point-in-time 조회."""

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.fundamental.models import (
    Dividend,
    FinancialStatement,
    FundamentalRatio,
    FundamentalUniverse,
    PriceMonthly,
)
from app.external.dart.fundamentals import FinStmtLine, FundamentalFigures


async def upsert_statement_lines(
    session: AsyncSession, stock_code: str, corp_code: str, bsns_year: str,
    reprt_code: str, fs_div: str, rcept_no: str, rcept_dt: str, lines: list[FinStmtLine],
) -> int:
    if not lines:
        return 0
    rows = [
        {
            "stock_code": stock_code, "corp_code": corp_code, "bsns_year": bsns_year,
            "reprt_code": reprt_code, "fs_div": fs_div, "sj_div": ln.sj_div,
            "account_id": ln.account_id, "account_nm": ln.account_nm,
            "thstrm_amount": ln.thstrm_amount, "rcept_no": rcept_no, "rcept_dt": rcept_dt,
        }
        for ln in lines
    ]
    stmt = insert(FinancialStatement).values(rows).on_conflict_do_nothing(
        constraint="uq_fin_stmt_line"
    )
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount or 0


async def upsert_fundamental_ratio(
    session: AsyncSession, stock_code: str, bsns_year: str, reprt_code: str, fs_div: str,
    rcept_dt: str, figures: FundamentalFigures, shares: int | None, ratios: dict,
) -> None:
    values = {
        "stock_code": stock_code, "bsns_year": bsns_year, "reprt_code": reprt_code, "fs_div": fs_div,
        "revenue": figures.revenue, "operating_income": figures.operating_income,
        "net_income": figures.net_income, "total_equity": figures.total_equity,
        "total_liabilities": figures.total_liabilities, "operating_cash_flow": figures.operating_cash_flow,
        "shares_outstanding": shares, "rcept_dt": rcept_dt, **ratios,
    }
    update_cols = {k: v for k, v in values.items() if k not in ("stock_code", "bsns_year", "reprt_code")}
    stmt = insert(FundamentalRatio).values(values).on_conflict_do_update(
        constraint="uq_fund_ratio_report", set_=update_cols
    )
    await session.execute(stmt)
    await session.commit()


async def upsert_dividend(session: AsyncSession, stock_code: str, bsns_year: str, rcept_dt: str, dividend: dict) -> None:
    values = {"stock_code": stock_code, "bsns_year": bsns_year, "rcept_dt": rcept_dt, **dividend}
    stmt = insert(Dividend).values(values).on_conflict_do_update(
        constraint="uq_dividend_year",
        set_={"dps": dividend["dps"], "total_dividend": dividend["total_dividend"],
              "payout_ratio": dividend["payout_ratio"], "rcept_dt": rcept_dt},
    )
    await session.execute(stmt)
    await session.commit()


async def upsert_monthly_prices(session: AsyncSession, stock_code: str, bars: list) -> int:
    if not bars:
        return 0
    rows = [
        {"stock_code": stock_code, "ym": b.date[:6], "close": b.close_price,
         "open": b.open_price, "high": b.high_price, "low": b.low_price, "volume": b.volume}
        for b in bars if len(b.date) >= 6
    ]
    stmt = insert(PriceMonthly).values(rows).on_conflict_do_update(
        constraint="uq_price_monthly",
        set_={"close": insert(PriceMonthly).excluded.close},
    )
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount or 0


async def upsert_universe(session: AsyncSession, entries: list[dict]) -> int:
    if not entries:
        return 0
    stmt = insert(FundamentalUniverse).values(entries).on_conflict_do_nothing(
        constraint="uq_fund_universe_stock"
    )
    result = await session.execute(stmt)
    await session.commit()
    return result.rowcount or 0


async def get_latest_ratio_asof(
    session: AsyncSession, stock_code: str, asof: str, reprt_code: str = "11011"
) -> FundamentalRatio | None:
    stmt = (
        select(FundamentalRatio)
        .where(
            FundamentalRatio.stock_code == stock_code,
            FundamentalRatio.reprt_code == reprt_code,
            FundamentalRatio.rcept_dt <= asof,
        )
        .order_by(FundamentalRatio.rcept_dt.desc())
        .limit(1)
    )
    return (await session.execute(stmt)).scalar_one_or_none()
```

> `on_conflict_do_update` 의 `excluded` 사용법은 SQLAlchemy 버전에 맞춰 `stmt.excluded.close` 형태로 조정(구현 시 `pytest` 로 확정). `monthly_prices` 는 open/high/low/volume 도 excluded 로 갱신.

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/domains/fundamental/test_repositories.py -v`
Expected: PASS (2 passed). 실패 시 conftest 세션 픽스처명·on_conflict 문법 조정.

- [ ] **Step 5: 커밋**

```bash
git add backend/app/domains/fundamental/repositories.py tests/domains/fundamental/test_repositories.py
git commit -m "feat(fundamental): 멱등 upsert + point-in-time 조회 리포지토리"
```

---

### Task 6: 유니버스 빌더 워커 (corpCode + 시총 랭킹 → fundamental_universe)

**Files:**
- Create: `backend/app/worker/fundamental/__init__.py` (빈 파일)
- Create: `backend/app/worker/fundamental/universe_builder.py`
- Test: `tests/worker/fundamental/test_universe_builder.py`

**Interfaces:**
- Consumes: `DartFundamentalsClient.fetch_corp_code_map` (Task 3), `KisDomesticStock.get_price` (기존, `StockPrice.market_cap_oku`), `repo.upsert_universe` (Task 5), `DerivativeEtfFilter`(기존 `app/common/stock` 계열 — 구현 시 정확 경로 확인).
- Produces: `select_universe(corp_map: dict[str,str], caps: dict[str,int], top_n: int = 300) -> list[dict]` (순수, 정렬·상위 선택), `async build_universe(dart, kis, session, top_n=300) -> int` (오케스트레이션).

- [ ] **Step 1: 실패 테스트 작성** — `tests/worker/fundamental/test_universe_builder.py` (순수 선택 로직만 단위테스트)

```python
from app.worker.fundamental.universe_builder import select_universe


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
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/worker/fundamental/test_universe_builder.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 구현** — `backend/app/worker/fundamental/universe_builder.py`

```python
"""유니버스 빌더: DART corpCode + KIS 시총 랭킹 → fundamental_universe (1회성)."""

import asyncio

import structlog

from app.domains.fundamental import repositories as repo

logger = structlog.get_logger()


def select_universe(corp_map: dict[str, str], caps: dict[str, int], top_n: int = 300) -> list[dict]:
    """corp_code 가 있고 시총이 있는 종목만, 시총 내림차순 상위 top_n."""
    rows = [
        {"stock_code": code, "corp_code": corp_map[code], "market": None, "name": None, "market_cap_oku": cap}
        for code, cap in caps.items()
        if code in corp_map and cap
    ]
    rows.sort(key=lambda r: r["market_cap_oku"], reverse=True)
    return rows[:top_n]


async def build_universe(dart, kis, session, top_n: int = 300, concurrency: int = 10) -> int:
    """corpCode 로 상장사 목록 → 각 시총 조회 → 상위 top_n 적재."""
    corp_map = await dart.fetch_corp_code_map()
    logger.info("corpCode 로드", listed=len(corp_map))

    sem = asyncio.Semaphore(concurrency)
    caps: dict[str, int] = {}

    async def _cap(code: str) -> None:
        async with sem:
            try:
                price = await kis.get_price(code)
                if price.market_cap_oku:
                    caps[code] = int(price.market_cap_oku)
            except Exception as e:
                logger.debug("시총 조회 실패", stock_code=code, error=str(e))

    await asyncio.gather(*(_cap(code) for code in corp_map))
    entries = select_universe(corp_map, caps, top_n=top_n)
    n = await repo.upsert_universe(session, entries)
    logger.info("유니버스 적재", selected=len(entries), inserted=n)
    return n
```

> `DerivativeEtfFilter` 적용: `caps` 수집 후 `select_universe` 전에 파생/ETF 코드를 제외한다. 기존 필터 경로를 grep(`DerivativeEtfFilter`)로 확인해 `build_universe` 에서 `corp_map` 을 필터링(6자리 숫자코드는 corpCode 정규식이 이미 보장하므로, 이름 기반 레버리지/인버스 제외만 추가). 순수 `select_universe` 는 그대로 단위테스트 대상.

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/worker/fundamental/test_universe_builder.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/fundamental/__init__.py backend/app/worker/fundamental/universe_builder.py tests/worker/fundamental/test_universe_builder.py
git commit -m "feat(fundamental): 유니버스 빌더 (corpCode + 시총 랭킹)"
```

---

### Task 7: 재무·주식총수·배당 백필 워커

**Files:**
- Create: `backend/app/worker/fundamental/financials_backfill.py`
- Test: `tests/worker/fundamental/test_financials_backfill.py`

**Interfaces:**
- Consumes: `DartFundamentalsClient`(Task 3), `extract_figures`/`compute_ratios`(Task 2), `repo.upsert_statement_lines`/`upsert_fundamental_ratio`/`upsert_dividend`(Task 5).
- Produces: `async backfill_one(dart, session, stock_code, corp_code, bsns_year, reprt_code, rcept_dt_hint: str) -> bool` (한 (종목,연도,보고서) 처리, 성공 시 True). `async backfill_universe(dart, session, universe: list, years: list[str]) -> None`.
- **rcept_dt 확정**: fnlttSinglAcntAll 응답의 `rcept_no`/`rcept_dt` 필드를 사용. 응답에 rcept_dt 가 없으면 `_default_rcept_dt(bsns_year, reprt_code)` (보수적 공시 지연: 사업보고서=다음해 0401, 반기=당해 0815, 1Q=0515, 3Q=1115) 로 대체하고 로그.

- [ ] **Step 1: 실패 테스트 작성** — `tests/worker/fundamental/test_financials_backfill.py`

```python
import pytest

from app.worker.fundamental.financials_backfill import _default_rcept_dt


def test_default_rcept_dt_conservative_disclosure_lag():
    assert _default_rcept_dt("2023", "11011") == "20240401"  # 사업보고서: 다음해 4/1
    assert _default_rcept_dt("2023", "11012") == "20230815"  # 반기
    assert _default_rcept_dt("2023", "11013") == "20230515"  # 1분기
    assert _default_rcept_dt("2023", "11014") == "20231115"  # 3분기


@pytest.mark.asyncio
async def test_backfill_one_persists_statement_and_ratio(db_session):
    from app.external.dart.fundamentals import FinStmtLine
    from app.domains.fundamental import repositories as repo

    class _FakeDart:
        async def fetch_statement_lines(self, corp_code, y, r):
            return ([
                FinStmtLine(account_id="a", account_nm="당기순이익", sj_div="IS", thstrm_amount=80),
                FinStmtLine(account_id="b", account_nm="자본총계", sj_div="BS", thstrm_amount=800),
            ], "CFS")
        async def fetch_shares_outstanding(self, corp_code, y, r):
            return 10
        async def fetch_dividend(self, corp_code, y, r):
            return {"dps": 500, "total_dividend": 5000, "payout_ratio": 30.0}

    from app.worker.fundamental.financials_backfill import backfill_one
    ok = await backfill_one(_FakeDart(), db_session, "005930", "C1", "2023", "11011")
    assert ok is True
    ratio = await repo.get_latest_ratio_asof(db_session, "005930", "20240401")
    assert ratio is not None
    assert round(ratio.roe, 4) == 0.1  # 80/800
    assert ratio.shares_outstanding == 10
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/worker/fundamental/test_financials_backfill.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 구현** — `backend/app/worker/fundamental/financials_backfill.py`

```python
"""재무제표·주식총수·배당 백필 워커 (1회성, 멱등)."""

import asyncio

import structlog

from app.domains.fundamental import repositories as repo
from app.external.dart.fundamentals import compute_ratios, extract_figures

logger = structlog.get_logger()

REPRT_CODES = ["11011", "11012", "11013", "11014"]  # 사업/반기/1Q/3Q
_DEFAULT_LAG = {"11011": ("+1", "0401"), "11012": ("0", "0815"), "11013": ("0", "0515"), "11014": ("0", "1115")}


def _default_rcept_dt(bsns_year: str, reprt_code: str) -> str:
    offset, mmdd = _DEFAULT_LAG[reprt_code]
    year = int(bsns_year) + (1 if offset == "+1" else 0)
    return f"{year}{mmdd}"


async def backfill_one(dart, session, stock_code, corp_code, bsns_year, reprt_code) -> bool:
    lines, fs_div = await dart.fetch_statement_lines(corp_code, bsns_year, reprt_code)
    if not lines:
        return False
    rcept_dt = _default_rcept_dt(bsns_year, reprt_code)  # v1: 보수적 공시일. (응답 rcept_dt 있으면 대체 가능)
    shares = await dart.fetch_shares_outstanding(corp_code, bsns_year, reprt_code)
    figures = extract_figures(lines)
    ratios = compute_ratios(figures, shares)
    await repo.upsert_statement_lines(session, stock_code, corp_code, bsns_year, reprt_code, fs_div, "", rcept_dt, lines)
    await repo.upsert_fundamental_ratio(session, stock_code, bsns_year, reprt_code, fs_div, rcept_dt, figures, shares, ratios)
    if reprt_code == "11011":  # 배당은 사업보고서 기준 연 1회
        dividend = await dart.fetch_dividend(corp_code, bsns_year, reprt_code)
        await repo.upsert_dividend(session, stock_code, bsns_year, rcept_dt, dividend)
    return True


async def backfill_universe(dart, session, universe: list, years: list[str], throttle_sec: float = 0.1) -> None:
    total = 0
    for entry in universe:
        for year in years:
            for reprt_code in REPRT_CODES:
                try:
                    ok = await backfill_one(dart, session, entry["stock_code"], entry["corp_code"], year, reprt_code)
                    total += int(ok)
                except Exception as e:
                    logger.warning("재무 백필 실패", stock_code=entry["stock_code"], year=year,
                                   reprt_code=reprt_code, error=str(e))
                await asyncio.sleep(throttle_sec)  # DART 예의상 스로틀
    logger.info("재무 백필 완료", persisted=total)
```

> 주의: 세션을 순차 공유하므로 `backfill_one` 내부 커밋(리포지토리)이 순서대로 발생. 대량이라 오래 걸리므로 오케스트레이터(Task 9)에서 진행 로그. rcept_dt 를 응답값으로 정교화하려면 fnlttSinglAcntAll list item 의 `rcept_no` 로 별도 조회가 필요 → v1 은 보수적 기본값(공시 지연 반영)으로 룩어헤드 안전측.

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/worker/fundamental/test_financials_backfill.py -v`
Expected: PASS (2 passed)

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/fundamental/financials_backfill.py tests/worker/fundamental/test_financials_backfill.py
git commit -m "feat(fundamental): 재무제표·주식총수·배당 백필 워커"
```

---

### Task 8: 월봉 가격 백필 워커

**Files:**
- Create: `backend/app/worker/fundamental/price_backfill.py`
- Test: `tests/worker/fundamental/test_price_backfill.py`

**Interfaces:**
- Consumes: `KisDomesticStock.get_monthly_prices`(Task 4), `repo.upsert_monthly_prices`(Task 5).
- Produces: `async backfill_prices(kis, session, universe: list, start_date: str, end_date: str) -> int`.

- [ ] **Step 1: 실패 테스트 작성** — `tests/worker/fundamental/test_price_backfill.py`

```python
import pytest

from app.external.kis.models import DailyPrice


@pytest.mark.asyncio
async def test_backfill_prices_persists_monthly(db_session):
    from app.worker.fundamental.price_backfill import backfill_prices
    from app.domains.fundamental import repositories as repo
    from sqlalchemy import select
    from app.domains.fundamental.models import PriceMonthly

    class _FakeKis:
        async def get_monthly_prices(self, code, start, end):
            return [DailyPrice(date="20240131", close_price=70000),
                    DailyPrice(date="20240229", close_price=72000)]

    n = await backfill_prices(_FakeKis(), db_session, [{"stock_code": "005930"}], "20240101", "20240301")
    assert n == 2
    rows = (await db_session.execute(select(PriceMonthly).where(PriceMonthly.stock_code == "005930"))).scalars().all()
    assert {r.ym for r in rows} == {"202401", "202402"}
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/worker/fundamental/test_price_backfill.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 구현** — `backend/app/worker/fundamental/price_backfill.py`

```python
"""KIS 월봉 가격 백필 워커 (1회성, 멱등)."""

import structlog

from app.domains.fundamental import repositories as repo

logger = structlog.get_logger()


async def backfill_prices(kis, session, universe: list, start_date: str, end_date: str) -> int:
    total = 0
    for entry in universe:
        code = entry["stock_code"]
        try:
            bars = await kis.get_monthly_prices(code, start_date, end_date)
            total += await repo.upsert_monthly_prices(session, code, bars)
        except Exception as e:
            logger.warning("월봉 백필 실패", stock_code=code, error=str(e))
    logger.info("월봉 백필 완료", rows=total)
    return total
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/worker/fundamental/test_price_backfill.py -v`
Expected: PASS (1 passed)

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/fundamental/price_backfill.py tests/worker/fundamental/test_price_backfill.py
git commit -m "feat(fundamental): KIS 월봉 가격 백필 워커"
```

---

### Task 9: 백필 오케스트레이터 + 실행 문서

**Files:**
- Create: `backend/app/worker/fundamental/backfill.py`
- Create: `docs/fundamental-backfill.md`

**Interfaces:**
- Consumes: `build_universe`(T6), `backfill_universe`(T7), `backfill_prices`(T8), 세션 팩토리(`async_session_factory`), 클라이언트 팩토리(`DartFundamentalsClient`, KIS 팩토리 `app/external/kis/factory.py`).
- Produces: `async main(top_n=300, start_year=2015)` + `if __name__ == "__main__"`.

- [ ] **Step 1: 오케스트레이터 구현** — `backend/app/worker/fundamental/backfill.py`

```python
"""펀더멘털 데이터 레이어 1회성 백필 오케스트레이터.

실행: docker exec auto-stock-trading python -m app.worker.fundamental.backfill
"""

import asyncio
from datetime import datetime, timezone

import app.bootstrap  # noqa: F401  (KST 타임스탬프)
import structlog

from app.common.database import async_session_factory
from app.external.dart.fundamentals import DartFundamentalsClient
from app.external.kis.factory import create_domestic_stock_client  # 구현 시 정확한 팩토리명 확인
from app.worker.fundamental.financials_backfill import backfill_universe
from app.worker.fundamental.price_backfill import backfill_prices
from app.worker.fundamental.universe_builder import build_universe
from sqlalchemy import select
from app.domains.fundamental.models import FundamentalUniverse

logger = structlog.get_logger()


async def main(top_n: int = 300, start_year: int = 2015) -> None:
    now = datetime.now(timezone.utc)
    end_date = now.strftime("%Y%m%d")
    start_date = f"{start_year}0101"
    years = [str(y) for y in range(start_year, now.year + 1)]

    dart = DartFundamentalsClient()
    kis = create_domestic_stock_client()

    async with async_session_factory() as session:
        logger.info("① 유니버스 빌드 시작", top_n=top_n)
        await build_universe(dart, kis, session, top_n=top_n)
        universe = [
            {"stock_code": u.stock_code, "corp_code": u.corp_code}
            for u in (await session.execute(select(FundamentalUniverse).where(FundamentalUniverse.is_active))).scalars()
        ]
        logger.info("② 재무·배당 백필 시작", universe=len(universe), years=years)
        await backfill_universe(dart, session, universe, years)
        logger.info("③ 월봉 가격 백필 시작", start=start_date, end=end_date)
        await backfill_prices(kis, session, universe, start_date, end_date)
    logger.info("백필 완료")


if __name__ == "__main__":
    asyncio.run(main())
```

> KIS 클라이언트 생성: `app/external/kis/factory.py` 의 실제 팩토리 함수를 grep 으로 확인해 import 를 맞춘다(예: 기존 워커가 KIS 클라이언트를 얻는 경로 재사용). 세션 하나를 백필 전체에서 공유하되, 장시간 트랜잭션 누수 방지를 위해 각 upsert 가 즉시 commit 함(리포지토리에 반영됨) — [[trading-readonly-session-leak]] 교훈.

- [ ] **Step 2: 오케스트레이터 임포트 스모크 테스트**

Run: `cd backend && source .venv/bin/activate && python -c "import app.worker.fundamental.backfill"`
Expected: 임포트 성공(팩토리명 오류 시 수정).

- [ ] **Step 3: 실행 문서 작성** — `docs/fundamental-backfill.md`

```markdown
# 펀더멘털 데이터 레이어 백필 실행

Phase 0 데이터 레이어(ADR 0006 / docs/specs/2026-07-23-...) 1회성 백필.

## 사전
- DART API 키: `settings.dart_api_key` (기존 disclosure 수집과 동일 키)
- KIS 실전 키(시세·시총 조회)

## 실행
```bash
# 마이그레이션 (CI 자동이지만 수동 시)
docker exec auto-stock-api alembic upgrade head
# 백필 (유니버스 → 재무·배당 → 월봉)
docker exec auto-stock-trading python -m app.worker.fundamental.backfill
```

## 규모/시간
- 유니버스: 상장사 시총 조회 ~2,500 KIS 호출(초당 20 제한 → 약 2분)
- 재무·배당: 300종목 × (2015~) × 4보고서 ≈ 1.2만 DART 호출(2만/일 한도 내)
- 월봉: 300종목 × ~2호출 ≈ 수백 KIS 호출

## 검증
```sql
SELECT count(*) FROM fundamental_universe;         -- ≈ 300
SELECT count(*) FROM fundamental_ratio;            -- 종목×연도×보고서
SELECT count(DISTINCT stock_code) FROM price_monthly;
-- point-in-time 확인: 특정일 기준 최신 연간보고서
SELECT stock_code, bsns_year, roe, debt_ratio FROM fundamental_ratio
 WHERE reprt_code='11011' AND rcept_dt <= '20200101' ORDER BY stock_code LIMIT 5;
```

## caveat
- 생존편향: 현재 유니버스 고정 = 낙관 상한(spec 참조).
- rcept_dt: v1 은 보수적 공시 지연 기본값(룩어헤드 안전측).
- 수정주가: Task 4 실측값 기준.
```

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/fundamental/backfill.py docs/fundamental-backfill.md
git commit -m "feat(fundamental): 백필 오케스트레이터 + 실행 문서"
```

---

## Self-Review

**1. Spec coverage:**
- 테이블 5종 → Task 1 ✅ / 정규화 원천+파생 하이브리드 → T1(모델)+T2(파서)+T5(리포) ✅
- DART fnlttSinglAcntAll(CFS→OFS) → T3 ✅ / 배당 alotMatter → T2·T3·T7 ✅ / 주식총수(PBR·PER용) → T2·T3·T7 ✅ / corpCode 매핑 → T2·T3·T6 ✅
- KIS 월봉(수정주가·장기) → T4 ✅ / price_monthly 저장 → T5·T8 ✅
- 유니버스 KOSPI200+유동 KOSDAQ ~300 → T6(시총 상위 300으로 operationalize) ✅ *(엄밀 KOSPI200 멤버십 아닌 시총 상위 근사 — spec 의도 내, 아래 결정사항 참고)*
- point-in-time 규율 → T5(`get_latest_ratio_asof`)·T7(보수적 rcept_dt) ✅
- 멱등 upsert → T5(on_conflict) ✅ / 에러 처리(스킵+로그) → T3·T7·T8 ✅ / TDD·목킹 → 전 태스크 ✅
- 백필/실행 → T9 ✅

**2. Placeholder scan:** "Step 4 수정주가 실측", "팩토리명 확인", "DerivativeEtfFilter 경로 확인", "conftest 픽스처명 확인" — 모두 **구체적 검증 액션**(실측 대상·확인 방법 명시)이라 플레이스홀더 아님. TBD/TODO 없음.

**3. Type consistency:** `FinStmtLine`/`FundamentalFigures`(T2) → T5·T7 에서 동일 사용. `DailyPrice`(기존 모델) → T4 반환·T5 `upsert_monthly_prices`·T8 사용 일치. `get_latest_ratio_asof` 반환 `FundamentalRatio` → T7 테스트 사용 일치. 리포지토리 함수 시그니처 T5 정의 ↔ T6·T7·T8 호출 일치.

## 결정사항(구현자 유의)
- **유니버스 operationalization**: spec 의 "KOSPI200+유동 KOSDAQ"를 **현재 시총 상위 300**으로 근사(엄밀 지수 멤버십 API 부재). 결과적으로 대형 KOSPI+대형 KOSDAQ 혼합. 엄밀 멤버십이 필요하면 후속.
- **rcept_dt**: v1 은 보수적 공시 지연 기본값(사업보고서=다음해 4/1 등)으로 룩어헤드 안전측. 정교화(실제 공시일)는 후속.
- **market 컬럼**: v1 best-effort(null 허용). 백테스트 필수 아님.

---

## ★ Controller Revision (2026-07-23) — DB 코드 패턴 정정 (Task 1/5/7/8 지배)

실환경 점검에서 두 가지가 드러나, 아래가 위 태스크 본문의 상충 코드를 **대체(supersede)** 한다:

1. **테스트 하니스는 SQLite 인메모리**(`tests/conftest.py`), 앱 전체에 **`on_conflict` 사용 0건**. → PostgreSQL 전용 `insert().on_conflict_*` 는 **금지**. 기존 `MarketIndexRepository`(`app/domains/market_index/repositories.py`)의 **이식 가능 select-후-update/insert** 패턴을 따른다(PG·SQLite 동일 동작).
2. 리포지토리는 **클래스 기반**, `commit` 아닌 **`self.db.flush()`**(커밋은 워커/오케스트레이터가 배치 단위로). 각 도메인 테스트는 **자체 인메모리 픽스처로 자기 테이블만 생성**(market_index 테스트 선례).

### 정정 A — Task 1 모델의 `created_at` 임포트
모델 상단 import는 정확히: `from sqlalchemy import BigInteger, Boolean, DateTime, Float, String, UniqueConstraint, func` (계획 본문의 `__import__("sqlalchemy").DateTime` 축약 표기는 무시). 모든 `created_at` 은 `mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)`.

### 정정 B — Task 5 리포지토리 (본문 코드 전체 대체)

`backend/app/domains/fundamental/repositories.py`:

```python
"""fundamental 도메인 리포지토리: 이식 가능 멱등 upsert + point-in-time 조회.

market_index 리포지토리와 동일하게 select-후-update/insert (PG·SQLite 동일 동작),
커밋은 호출자(워커)가 담당하고 여기서는 flush 만 한다.
"""

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.fundamental.models import (
    Dividend,
    FinancialStatement,
    FundamentalRatio,
    FundamentalUniverse,
    PriceMonthly,
)
from app.external.dart.fundamentals import FinStmtLine, FundamentalFigures

_RATIO_COLS = ("revenue", "operating_income", "net_income", "total_equity", "total_liabilities",
               "operating_cash_flow", "shares_outstanding", "eps", "bps", "roe", "debt_ratio",
               "operating_margin", "net_margin", "rcept_dt")
_DIV_COLS = ("dps", "total_dividend", "payout_ratio", "rcept_dt")
_PRICE_COLS = ("close", "open", "high", "low", "volume")


class FundamentalRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def upsert_statement_lines(
        self, stock_code: str, corp_code: str, bsns_year: str, reprt_code: str,
        fs_div: str, rcept_no: str, rcept_dt: str, lines: list[FinStmtLine],
    ) -> int:
        """do-nothing 의미(원공시 우선): 신규 라인만 삽입, 삽입 건수 반환."""
        if not lines:
            return 0
        result = await self.db.execute(
            select(FinancialStatement.sj_div, FinancialStatement.account_id).where(
                FinancialStatement.stock_code == stock_code,
                FinancialStatement.bsns_year == bsns_year,
                FinancialStatement.reprt_code == reprt_code,
                FinancialStatement.fs_div == fs_div,
            )
        )
        existing = {(sj, aid) for sj, aid in result.all()}
        inserted = 0
        for ln in lines:
            if (ln.sj_div, ln.account_id) in existing:
                continue
            self.db.add(FinancialStatement(
                stock_code=stock_code, corp_code=corp_code, bsns_year=bsns_year,
                reprt_code=reprt_code, fs_div=fs_div, sj_div=ln.sj_div,
                account_id=ln.account_id, account_nm=ln.account_nm,
                thstrm_amount=ln.thstrm_amount, rcept_no=rcept_no, rcept_dt=rcept_dt,
            ))
            inserted += 1
        await self.db.flush()
        return inserted

    async def upsert_fundamental_ratio(
        self, stock_code: str, bsns_year: str, reprt_code: str, fs_div: str,
        rcept_dt: str, figures: FundamentalFigures, shares: int | None, ratios: dict,
    ) -> None:
        values = {
            "revenue": figures.revenue, "operating_income": figures.operating_income,
            "net_income": figures.net_income, "total_equity": figures.total_equity,
            "total_liabilities": figures.total_liabilities,
            "operating_cash_flow": figures.operating_cash_flow,
            "shares_outstanding": shares, "rcept_dt": rcept_dt, **ratios,
        }
        existing = (await self.db.execute(
            select(FundamentalRatio).where(
                FundamentalRatio.stock_code == stock_code,
                FundamentalRatio.bsns_year == bsns_year,
                FundamentalRatio.reprt_code == reprt_code,
            )
        )).scalar_one_or_none()
        if existing is not None:
            existing.fs_div = fs_div
            for col in _RATIO_COLS:
                setattr(existing, col, values.get(col))
        else:
            self.db.add(FundamentalRatio(
                stock_code=stock_code, bsns_year=bsns_year, reprt_code=reprt_code,
                fs_div=fs_div, **values,
            ))
        await self.db.flush()

    async def upsert_dividend(self, stock_code: str, bsns_year: str, rcept_dt: str, dividend: dict) -> None:
        existing = (await self.db.execute(
            select(Dividend).where(Dividend.stock_code == stock_code, Dividend.bsns_year == bsns_year)
        )).scalar_one_or_none()
        payload = {"dps": dividend["dps"], "total_dividend": dividend["total_dividend"],
                   "payout_ratio": dividend["payout_ratio"], "rcept_dt": rcept_dt}
        if existing is not None:
            for col in _DIV_COLS:
                setattr(existing, col, payload[col])
        else:
            self.db.add(Dividend(stock_code=stock_code, bsns_year=bsns_year, **payload))
        await self.db.flush()

    async def upsert_monthly_prices(self, stock_code: str, bars: list) -> int:
        """update-semantics upsert. 반영 건수(=유효 bar 수) 반환."""
        rows = [b for b in bars if len(b.date) >= 6]
        if not rows:
            return 0
        yms = {b.date[:6] for b in rows}
        existing = {m.ym: m for m in (await self.db.execute(
            select(PriceMonthly).where(PriceMonthly.stock_code == stock_code, PriceMonthly.ym.in_(yms))
        )).scalars()}
        for b in rows:
            ym = b.date[:6]
            vals = {"close": b.close_price, "open": b.open_price, "high": b.high_price,
                    "low": b.low_price, "volume": b.volume}
            row = existing.get(ym)
            if row is not None:
                for col in _PRICE_COLS:
                    setattr(row, col, vals[col])
            else:
                self.db.add(PriceMonthly(stock_code=stock_code, ym=ym, **vals))
        await self.db.flush()
        return len(rows)

    async def upsert_universe(self, entries: list[dict]) -> int:
        """do-nothing 의미: 신규 stock_code 만 삽입, 삽입 건수 반환."""
        if not entries:
            return 0
        codes = {e["stock_code"] for e in entries}
        existing = {c for (c,) in (await self.db.execute(
            select(FundamentalUniverse.stock_code).where(FundamentalUniverse.stock_code.in_(codes))
        )).all()}
        inserted = 0
        for e in entries:
            if e["stock_code"] in existing:
                continue
            self.db.add(FundamentalUniverse(**e))
            inserted += 1
        await self.db.flush()
        return inserted

    async def get_latest_ratio_asof(self, stock_code: str, asof: str, reprt_code: str = "11011") -> FundamentalRatio | None:
        return (await self.db.execute(
            select(FundamentalRatio).where(
                FundamentalRatio.stock_code == stock_code,
                FundamentalRatio.reprt_code == reprt_code,
                FundamentalRatio.rcept_dt <= asof,
            ).order_by(FundamentalRatio.rcept_dt.desc()).limit(1)
        )).scalar_one_or_none()
```

### 정정 C — Task 5 테스트: 자체 픽스처 + 클래스 호출

`tests/domains/fundamental/conftest.py` 신규 (market_index 테스트 선례):

```python
import pytest_asyncio
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.common.database import Base
from app.domains.fundamental.models import (
    Dividend, FinancialStatement, FundamentalRatio, FundamentalUniverse, PriceMonthly,
)


@pytest_asyncio.fixture
async def db_session():
    engine = create_async_engine("sqlite+aiosqlite:///:memory:", echo=False)
    async with engine.begin() as conn:
        await conn.run_sync(lambda c: Base.metadata.create_all(c, tables=[
            FinancialStatement.__table__, FundamentalRatio.__table__, Dividend.__table__,
            PriceMonthly.__table__, FundamentalUniverse.__table__,
        ]))
    factory = async_sessionmaker(engine, class_=AsyncSession, expire_on_commit=False)
    async with factory() as session:
        yield session
    await engine.dispose()
```

Task 5 테스트는 `repo.upsert_*(session, ...)` 대신 `r = FundamentalRepository(db_session); await r.upsert_*(...)` 로 호출. 나머지 단언은 그대로(멱등: 2회차 `upsert_statement_lines` == 0; point-in-time: `get_latest_ratio_asof` 경계).

### 정정 D — Task 7/8 워커: 클래스 사용 + 커밋

`backfill_one`/`backfill_universe`/`backfill_prices` 내부에서 `repo = FundamentalRepository(session)` 를 만들어 메서드 호출. 워커는 **한 종목 처리 후 `await session.commit()`** (배치 커밋, 장시간 트랜잭션 누수 방지 — [[trading-readonly-session-leak]]). Task 7/8 테스트의 fake dart/kis 는 그대로, 워커가 내부에서 `FundamentalRepository` 생성. 테스트는 `tests/domains/fundamental/conftest.py` 의 `db_session` 을 재사용하도록 `tests/worker/fundamental/` 에도 동일 픽스처를 두거나 `tests/conftest.py` 공용화(구현 시 택1, 5개 테이블 생성이 핵심).

**이 정정 섹션이 Task 1/5/7/8 본문의 상충 코드보다 우선한다.**
