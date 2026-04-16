"""스크리닝 로그 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, ForeignKey, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class ScanLog(Base):
    __tablename__ = "scan_log"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    strategy_config_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False),
        ForeignKey("strategy_config.id"),
        index=True,
    )
    strategy_type: Mapped[str] = mapped_column(String(32), nullable=False, index=True)
    scanned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    total_checked: Mapped[int] = mapped_column(Integer, default=0)  # 스캔 대상 수
    candidates_found: Mapped[int] = mapped_column(Integer, default=0)  # 1차 필터 통과
    filter_passed: Mapped[int] = mapped_column(Integer, default=0)  # 필터 통과 수 (품질/AI)
    candidates_passed: Mapped[int] = mapped_column(Integer, default=0)  # 최종 통과 (AI 포함)
    status: Mapped[str] = mapped_column(String(16), default="success")  # success | error | no_data
    message: Mapped[str] = mapped_column(Text, default="")  # 요약 메시지
    trading_mode: Mapped[str] = mapped_column(String(8), nullable=False, server_default="mock", index=True)

    __table_args__ = ({"comment": "전략별 스크리닝 실행 이력"},)
