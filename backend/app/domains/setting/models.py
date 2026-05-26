"""설정 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import JSON, Boolean, DateTime, Integer, String, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class StrategyConfig(Base):
    __tablename__ = "strategy_config"

    # default(Python uuid4) + server_default(Postgres gen_random_uuid) 둘 다 둠 — ORM 경로는
    # Python에서, raw SQL INSERT(마이그레이션 등)는 DB에서 채워진다. Alembic q9i0j1k2l3m4 동기.
    id: Mapped[str] = mapped_column(
        UUID(as_uuid=False),
        primary_key=True,
        default=lambda: str(uuid4()),
        server_default=text("gen_random_uuid()"),
    )
    name: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    display_name: Mapped[str] = mapped_column(String(128), nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)  # strategy | screener | risk
    config: Mapped[dict] = mapped_column(JSON().with_variant(JSONB(), "postgresql"), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    # 전략 메타데이터 — 프론트엔드 동적 렌더링용
    color: Mapped[str | None] = mapped_column(String(16))  # 프론트 색상 (blue, purple 등)
    sort_order: Mapped[int] = mapped_column(Integer, default=99)  # UI 정렬 순서
    scan_tag: Mapped[str | None] = mapped_column(String(32))  # Disclosure report_nm 태그 ([RSI모멘텀] 등)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False
    )

    __table_args__ = (
        {
            "comment": "전략/스크리너/리스크 설정 (JSON 기반 유연한 파라미터)",
            "extend_existing": True,
        },
    )
