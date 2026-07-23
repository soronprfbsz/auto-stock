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

_RATIO_COLS = (
    "revenue",
    "operating_income",
    "net_income",
    "total_equity",
    "total_liabilities",
    "operating_cash_flow",
    "shares_outstanding",
    "eps",
    "bps",
    "roe",
    "debt_ratio",
    "operating_margin",
    "net_margin",
    "rcept_dt",
)
_DIV_COLS = ("dps", "total_dividend", "payout_ratio", "rcept_dt")
_PRICE_COLS = ("close", "open", "high", "low", "volume", "trade_date")


class FundamentalRepository:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def upsert_statement_lines(
        self,
        stock_code: str,
        corp_code: str,
        bsns_year: str,
        reprt_code: str,
        fs_div: str,
        rcept_no: str,
        rcept_dt: str,
        lines: list[FinStmtLine],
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
            self.db.add(
                FinancialStatement(
                    stock_code=stock_code,
                    corp_code=corp_code,
                    bsns_year=bsns_year,
                    reprt_code=reprt_code,
                    fs_div=fs_div,
                    sj_div=ln.sj_div,
                    account_id=ln.account_id,
                    account_nm=ln.account_nm,
                    thstrm_amount=ln.thstrm_amount,
                    rcept_no=rcept_no,
                    rcept_dt=rcept_dt,
                )
            )
            inserted += 1
        await self.db.flush()
        return inserted

    async def upsert_fundamental_ratio(
        self,
        stock_code: str,
        bsns_year: str,
        reprt_code: str,
        fs_div: str,
        rcept_dt: str,
        figures: FundamentalFigures,
        shares: int | None,
        ratios: dict,
    ) -> None:
        values = {
            "revenue": figures.revenue,
            "operating_income": figures.operating_income,
            "net_income": figures.net_income,
            "total_equity": figures.total_equity,
            "total_liabilities": figures.total_liabilities,
            "operating_cash_flow": figures.operating_cash_flow,
            "shares_outstanding": shares,
            "rcept_dt": rcept_dt,
            **ratios,
        }
        existing = (
            await self.db.execute(
                select(FundamentalRatio).where(
                    FundamentalRatio.stock_code == stock_code,
                    FundamentalRatio.bsns_year == bsns_year,
                    FundamentalRatio.reprt_code == reprt_code,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            existing.fs_div = fs_div
            for col in _RATIO_COLS:
                setattr(existing, col, values.get(col))
        else:
            self.db.add(
                FundamentalRatio(
                    stock_code=stock_code,
                    bsns_year=bsns_year,
                    reprt_code=reprt_code,
                    fs_div=fs_div,
                    **values,
                )
            )
        await self.db.flush()

    async def upsert_dividend(self, stock_code: str, bsns_year: str, rcept_dt: str, dividend: dict) -> None:
        existing = (
            await self.db.execute(
                select(Dividend).where(Dividend.stock_code == stock_code, Dividend.bsns_year == bsns_year)
            )
        ).scalar_one_or_none()
        payload = {
            "dps": dividend["dps"],
            "total_dividend": dividend["total_dividend"],
            "payout_ratio": dividend["payout_ratio"],
            "rcept_dt": rcept_dt,
        }
        if existing is not None:
            for col in _DIV_COLS:
                setattr(existing, col, payload[col])
        else:
            self.db.add(Dividend(stock_code=stock_code, bsns_year=bsns_year, **payload))
        await self.db.flush()

    async def upsert_monthly_prices(self, stock_code: str, bars: list) -> int:
        """update-semantics upsert. 반영 건수(=유효 월 수) 반환.

        KIS 페이지네이션(cursor_end = 최소일-1)은 경계 달을 두 페이지에 걸쳐 돌려줄 수 있어
        한 호출 안에 같은 ym 봉이 둘 이상 올 수 있다. 그대로 add 하면 uq_price_monthly 위반으로
        그 종목의 가격 이력 전체가 날아가므로 호출 내에서 먼저 ym 기준 중복을 제거한다
        (월말 종가가 이기도록 date 가 가장 늦은 봉을 채택).
        """
        latest_by_ym: dict[str, object] = {}
        for b in bars:
            if len(b.date) < 6:
                continue
            prev = latest_by_ym.get(b.date[:6])
            if prev is None or b.date > prev.date:
                latest_by_ym[b.date[:6]] = b
        if not latest_by_ym:
            return 0
        existing = {
            m.ym: m
            for m in (
                await self.db.execute(
                    select(PriceMonthly).where(PriceMonthly.stock_code == stock_code, PriceMonthly.ym.in_(latest_by_ym))
                )
            ).scalars()
        }
        for ym, b in latest_by_ym.items():
            vals = {
                "close": b.close_price,
                "open": b.open_price,
                "high": b.high_price,
                "low": b.low_price,
                "volume": b.volume,
                "trade_date": b.date,
            }
            row = existing.get(ym)
            if row is not None:
                for col in _PRICE_COLS:
                    setattr(row, col, vals[col])
            else:
                self.db.add(PriceMonthly(stock_code=stock_code, ym=ym, **vals))
        await self.db.flush()
        return len(latest_by_ym)

    async def upsert_universe(self, entries: list[dict]) -> int:
        """do-nothing 의미: 신규 stock_code 만 삽입, 삽입 건수 반환."""
        if not entries:
            return 0
        codes = {e["stock_code"] for e in entries}
        existing = {
            c
            for (c,) in (
                await self.db.execute(
                    select(FundamentalUniverse.stock_code).where(FundamentalUniverse.stock_code.in_(codes))
                )
            ).all()
        }
        inserted = 0
        for e in entries:
            if e["stock_code"] in existing:
                continue
            self.db.add(FundamentalUniverse(**e))
            inserted += 1
        await self.db.flush()
        return inserted

    async def get_persisted_ratio_keys(self) -> set[tuple[str, str, str]]:
        """이미 적재된 (stock_code, bsns_year, reprt_code) 전체 집합. 백필 재개 시 skip 판단용."""
        result = await self.db.execute(
            select(FundamentalRatio.stock_code, FundamentalRatio.bsns_year, FundamentalRatio.reprt_code)
        )
        return {(code, year, reprt) for code, year, reprt in result.all()}

    async def get_latest_ratio_asof(
        self, stock_code: str, asof: str, reprt_code: str = "11011"
    ) -> FundamentalRatio | None:
        return (
            await self.db.execute(
                select(FundamentalRatio)
                .where(
                    FundamentalRatio.stock_code == stock_code,
                    FundamentalRatio.reprt_code == reprt_code,
                    FundamentalRatio.rcept_dt <= asof,
                )
                .order_by(FundamentalRatio.rcept_dt.desc())
                .limit(1)
            )
        ).scalar_one_or_none()

    async def get_price_asof(self, stock_code: str, asof: str) -> PriceMonthly | None:
        """기준일(YYYYMMDD) 시점에 실제로 존재했던 최신 월봉.

        trade_date(실제 거래일) 기준이라 월중 기준일이 월말 종가를 집어가는 룩어헤드를 막는다.
        trade_date 가 없는 레거시 행은 시점 보장을 못 하므로 제외한다.
        """
        return (
            await self.db.execute(
                select(PriceMonthly)
                .where(
                    PriceMonthly.stock_code == stock_code,
                    PriceMonthly.trade_date.is_not(None),
                    PriceMonthly.trade_date <= asof,
                )
                .order_by(PriceMonthly.trade_date.desc())
                .limit(1)
            )
        ).scalar_one_or_none()
