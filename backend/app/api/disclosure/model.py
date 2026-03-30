"""공시 정보 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Float, Integer, String, Text, Boolean, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class Disclosure(Base):
    __tablename__ = "disclosure"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    rcept_no: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    corp_name: Mapped[str] = mapped_column(String(100), nullable=False)
    report_nm: Mapped[str] = mapped_column(String(500), nullable=False)
    rcept_dt: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    corp_cls: Mapped[str] = mapped_column(String(1), nullable=False)

    # AI 분석 결과
    ai_score: Mapped[float | None] = mapped_column(Float)
    ai_sentiment: Mapped[str | None] = mapped_column(String(16))
    ai_reasoning: Mapped[str | None] = mapped_column(Text)
    is_actionable: Mapped[bool | None] = mapped_column(Boolean, default=False)

    # 제외 사유
    exclude_reason: Mapped[str | None] = mapped_column(String(100))

    # 진입 추적
    entered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
