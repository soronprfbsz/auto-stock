"""펀더멘털(재무제표·비율·배당·월봉·유니버스) SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, Boolean, DateTime, Float, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class FinancialStatement(Base):
    """DART fnlttSinglAcntAll 라인아이템 원천(진실의 원천)."""

    __tablename__ = "financial_statement"
    __table_args__ = (
        UniqueConstraint(
            "stock_code",
            "bsns_year",
            "reprt_code",
            "fs_div",
            "sj_div",
            "account_id",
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
    account_id: Mapped[str] = mapped_column(String(300), nullable=False)
    account_nm: Mapped[str] = mapped_column(String(200), nullable=False)
    thstrm_amount: Mapped[int | None] = mapped_column(BigInteger)
    rcept_no: Mapped[str] = mapped_column(String(40), nullable=False)
    rcept_dt: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FundamentalRatio(Base):
    """보고서당 1행. 가격무관 지표 + 발행주식수(PBR/PER는 조회시 가격과 계산)."""

    __tablename__ = "fundamental_ratio"
    __table_args__ = (UniqueConstraint("stock_code", "bsns_year", "reprt_code", name="uq_fund_ratio_report"),)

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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class PriceMonthly(Base):
    """KIS 월봉(수정주가). ym=YYYYMM."""

    __tablename__ = "price_monthly"
    __table_args__ = (UniqueConstraint("stock_code", "ym", name="uq_price_monthly"),)

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    ym: Mapped[str] = mapped_column(String(6), nullable=False, index=True)
    # 봉의 실제 거래일(YYYYMMDD). ym 만 두면 월중 기준일 조회가 월말 종가를 집어가는
    # 월중 룩어헤드를 코드로 막을 수 없다(get_price_asof 가 이 컬럼을 쓴다).
    trade_date: Mapped[str | None] = mapped_column(String(8), index=True)
    close: Mapped[int] = mapped_column(BigInteger, nullable=False)
    open: Mapped[int | None] = mapped_column(BigInteger)
    high: Mapped[int | None] = mapped_column(BigInteger)
    low: Mapped[int | None] = mapped_column(BigInteger)
    volume: Mapped[int | None] = mapped_column(BigInteger)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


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
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
