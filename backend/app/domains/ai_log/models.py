"""AI 판단 이력 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Integer, Numeric, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class AiDecision(Base):
    __tablename__ = "ai_decision"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    strategy_type: Mapped[str | None] = mapped_column(String(32))
    decision: Mapped[str] = mapped_column(String(8), nullable=False)  # buy|sell|hold
    confidence: Mapped[float | None] = mapped_column(Numeric(5, 4))
    indicator_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    prompt_text: Mapped[str] = mapped_column(Text, nullable=False)
    response_text: Mapped[str] = mapped_column(Text, nullable=False)
    provider: Mapped[str] = mapped_column(String(16), nullable=False)
    model: Mapped[str] = mapped_column(String(32), nullable=False)
    token_usage_input: Mapped[int | None] = mapped_column(Integer)
    token_usage_output: Mapped[int | None] = mapped_column(Integer)
    cost_usd: Mapped[float | None] = mapped_column(Numeric(10, 6))
    decided_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    trading_mode: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mock", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
