"""매매 이력 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class Trade(Base):
    __tablename__ = "trade"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    stock_name: Mapped[str] = mapped_column(String(64), nullable=False)
    side: Mapped[str] = mapped_column(String(4), nullable=False)  # buy|sell
    order_type: Mapped[str] = mapped_column(String(8), nullable=False, default="market")
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    price: Mapped[int] = mapped_column(BigInteger, nullable=False)
    total_amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", index=True)
    ai_decision_id: Mapped[str | None] = mapped_column(UUID(as_uuid=False), ForeignKey("ai_decision.id"))
    strategy_type: Mapped[str | None] = mapped_column(String(32))
    kis_order_no: Mapped[str | None] = mapped_column(String(32))
    trade_reason: Mapped[str | None] = mapped_column(String(64))  # 매수/매도 사유
    error_message: Mapped[str | None] = mapped_column(Text)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    trading_mode: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mock", index=True)
    # clock_timestamp(): 실제 INSERT/UPDATE 발화 시각. now()=transaction_timestamp()는 트랜잭션 시작 시각이라
    # idle 트랜잭션이 길어지면 created_at이 실제보다 과거로 박혀 reconciler age 계산을 왜곡한다.
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.clock_timestamp(), nullable=False, index=True
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.clock_timestamp(),
        onupdate=func.clock_timestamp(),
        nullable=False,
    )
