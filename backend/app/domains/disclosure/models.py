"""공시 정보 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import Boolean, DateTime, Float, ForeignKey, String, Text, UniqueConstraint, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class Disclosure(Base):
    __tablename__ = "disclosure"
    __table_args__ = (UniqueConstraint("rcept_no", "trading_mode", name="uq_disclosure_rcept_no_mode"),)

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    rcept_no: Mapped[str] = mapped_column(String(40), nullable=False)
    strategy_config_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("strategy_config.id"),
        index=True,
    )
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

    # 이벤트 분류
    event_type: Mapped[str | None] = mapped_column(String(20))  # earnings|contract|buyback|approval|other
    risk_flags: Mapped[str | None] = mapped_column(Text)  # JSON: ["overpriced","one_off"] 등

    # 제외 사유
    exclude_reason: Mapped[str | None] = mapped_column(String(100))

    # 진입 추적
    entry_score: Mapped[float | None] = mapped_column(Float)  # 최종 진입 점수
    scan_price: Mapped[int | None] = mapped_column()  # 후보 등록 시점 가격
    entered_price: Mapped[int | None] = mapped_column()  # 진입가
    entered_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    exit_due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))  # 보유 만기일

    is_representative: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        server_default="false",
        default=False,
        index=True,
    )
    trading_mode: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mock", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
