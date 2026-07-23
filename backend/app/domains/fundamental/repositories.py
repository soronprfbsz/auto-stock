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
_PRICE_COLS = ("close", "open", "high", "low", "volume")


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
        """update-semantics upsert. 반영 건수(=유효 bar 수) 반환."""
        rows = [b for b in bars if len(b.date) >= 6]
        if not rows:
            return 0
        yms = {b.date[:6] for b in rows}
        existing = {
            m.ym: m
            for m in (
                await self.db.execute(
                    select(PriceMonthly).where(PriceMonthly.stock_code == stock_code, PriceMonthly.ym.in_(yms))
                )
            ).scalars()
        }
        for b in rows:
            ym = b.date[:6]
            vals = {
                "close": b.close_price,
                "open": b.open_price,
                "high": b.high_price,
                "low": b.low_price,
                "volume": b.volume,
            }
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
