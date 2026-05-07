"""스크리닝 상세 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import BigInteger, DateTime, Float, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class ScanDetail(Base):
    __tablename__ = "scan_detail"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    scan_log_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("scan_log.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    stock_code: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    stock_name: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    phase: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # phase values: candidate | signal | quality_pass | quality_block | ai_pass | ai_block | entry
    signals: Mapped[dict | None] = mapped_column(JSONB)
    block_reason: Mapped[str | None] = mapped_column(String(2000))
    score: Mapped[float | None] = mapped_column(Float)
    detail: Mapped[str] = mapped_column(Text, default="")
    ai_decision_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("ai_decision.id", ondelete="SET NULL"),
    )
    # 가격 추적 (전략 개선 분석용)
    price_at_event: Mapped[int | None] = mapped_column(BigInteger, comment="이벤트 발생 시점 현재가")
    context: Mapped[dict | None] = mapped_column(JSONB, comment="진입 판단 맥락")
    # 1/2/3분: 스캘핑 holding period (180~240초) 분석용
    # 5/10분: 데이트레이딩/단기 분석용
    price_after_1m: Mapped[int | None] = mapped_column(BigInteger, comment="1분 후 가격 (배치 백필)")
    price_after_2m: Mapped[int | None] = mapped_column(BigInteger, comment="2분 후 가격 (배치 백필)")
    price_after_3m: Mapped[int | None] = mapped_column(BigInteger, comment="3분 후 가격 (배치 백필)")
    price_after_5m: Mapped[int | None] = mapped_column(BigInteger, comment="5분 후 가격 (배치 백필)")
    price_after_10m: Mapped[int | None] = mapped_column(BigInteger, comment="10분 후 가격 (배치 백필)")
    strategy_type: Mapped[str | None] = mapped_column(String(32), comment="전략 타입")
    pipeline_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        index=True,
        comment="파이프라인 그룹 식별자 (같은 종목의 candidate~terminal을 묶음)",
    )

    trading_mode: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mock", index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = ({"comment": "스크리닝 종목별 상세 이력"},)
