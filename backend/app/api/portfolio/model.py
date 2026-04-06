"""보유 종목 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, DateTime, Integer, String, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class Holding(Base):
    __tablename__ = "holding"
    __table_args__ = (
        UniqueConstraint("stock_code", "strategy_type", "trading_mode", name="uq_holding_stock_strategy_mode"),
    )

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False)
    stock_name: Mapped[str] = mapped_column(String(64), nullable=False)
    strategy_type: Mapped[str] = mapped_column(String(32), nullable=False, default="swing")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    average_buy_price: Mapped[int] = mapped_column(BigInteger, nullable=False)
    trading_mode: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mock", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)
