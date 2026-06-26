"""시장 지수 일별 시세 SQLAlchemy 모델.

US(S&P500·Nasdaq) / KR(KOSPI·KOSDAQ) 일별 OHLC. 전일 미국장→익일 국장 레짐
분석·게이팅의 데이터 소스. (index_code, trade_date) 유니크로 멱등 적재.
"""

from datetime import date, datetime
from uuid import uuid4

from sqlalchemy import (
    BigInteger,
    Date,
    DateTime,
    Float,
    String,
    UniqueConstraint,
    func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class MarketIndexDaily(Base):
    __tablename__ = "market_index_daily"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    # 내부 정규 코드: SPX(S&P500) / NDQ(Nasdaq Composite) / KOSPI / KOSDAQ
    index_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    # 지수 현지 거래일 (US 지수는 US 거래일, KR 지수는 KR 거래일)
    trade_date: Mapped[date] = mapped_column(Date, nullable=False)
    open_price: Mapped[float] = mapped_column(Float, nullable=False)
    high_price: Mapped[float] = mapped_column(Float, nullable=False)
    low_price: Mapped[float] = mapped_column(Float, nullable=False)
    close_price: Mapped[float] = mapped_column(Float, nullable=False)
    volume: Mapped[int | None] = mapped_column(BigInteger)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="fred")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )

    __table_args__ = (
        UniqueConstraint("index_code", "trade_date", name="uq_market_index_daily_code_date"),
        {"comment": "시장 지수 일별 OHLC (US/KR, 레짐 분석용)"},
    )
