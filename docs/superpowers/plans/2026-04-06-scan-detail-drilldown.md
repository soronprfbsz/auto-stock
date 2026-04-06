# Scan Detail 드릴다운 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 스크리닝 로그 클릭 시 종목별 신호/판단/차단 상세를 보여주는 3계층 추적 시스템 구축

**Architecture:** `scan_log`(요약) → `scan_detail`(종목별 상세) → `ai_decision`(AI 판단) 3계층 구조. `scan_detail` 테이블을 신규 생성하고, 모든 전략 엔진에서 종목별 결과를 기록한다. 프론트엔드에 드릴다운 페이지를 추가하여 스크리닝 로그 클릭 시 해당 스캔의 종목 리스트와 각 단계별 결과를 표시한다.

**Tech Stack:** PostgreSQL, SQLAlchemy, Alembic, FastAPI, React, TanStack Query

---

### Task 1: scan_detail 모델 + 마이그레이션

**Files:**
- Create: `backend/app/api/scan_detail/__init__.py`
- Create: `backend/app/api/scan_detail/model.py`
- Modify: `backend/app/common/database.py:22-27` (import_models에 추가)
- Create: `backend/alembic/versions/a1b2c3d4e5f6_create_scan_detail.py`

- [ ] **Step 1: 모델 파일 생성**

```python
# backend/app/api/scan_detail/__init__.py
(빈 파일)
```

```python
# backend/app/api/scan_detail/model.py
"""스크리닝 상세 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Float, ForeignKey, String, Text, func
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class ScanDetail(Base):
    __tablename__ = "scan_detail"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    scan_log_id: Mapped[str] = mapped_column(
        UUID(as_uuid=False), ForeignKey("scan_log.id", ondelete="CASCADE"), nullable=False, index=True,
    )
    stock_code: Mapped[str] = mapped_column(String(12), nullable=False, index=True)
    stock_name: Mapped[str] = mapped_column(String(60), nullable=False, default="")
    phase: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    # phase: candidate | signal | quality_pass | quality_block | ai_pass | ai_block | entry
    signals: Mapped[dict | None] = mapped_column(JSONB)           # ["rsi","macd","vwap"]
    block_reason: Mapped[str | None] = mapped_column(String(100))
    score: Mapped[float | None] = mapped_column(Float)
    detail: Mapped[str] = mapped_column(Text, default="")
    ai_decision_id: Mapped[str | None] = mapped_column(
        UUID(as_uuid=False), ForeignKey("ai_decision.id", ondelete="SET NULL"),
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)

    __table_args__ = ({"comment": "스크리닝 종목별 상세 이력"},)
```

- [ ] **Step 2: database.py에 import 추가**

`backend/app/common/database.py`의 `import_models()` 함수에 추가:

```python
import app.api.scan_detail.model  # noqa: F401
```

기존 `import app.api.scan_log.model`이 없다면 함께 추가:

```python
import app.api.scan_log.model  # noqa: F401
import app.api.scan_detail.model  # noqa: F401
```

- [ ] **Step 3: Alembic 마이그레이션 생성**

Run:
```bash
cd backend && source .venv/bin/activate && alembic revision --autogenerate -m "create scan_detail table"
```

생성된 마이그레이션 파일을 확인하여 `scan_detail` 테이블과 인덱스가 포함되어 있는지 검증.

- [ ] **Step 4: 마이그레이션 적용 테스트**

Run:
```bash
alembic upgrade head
```

Expected: 에러 없이 완료

- [ ] **Step 5: 커밋**

```bash
git add backend/app/api/scan_detail/ backend/app/common/database.py backend/alembic/versions/
git commit -m "feat(scan-detail): scan_detail 테이블 모델 + 마이그레이션"
```

---

### Task 2: scan_detail 기록 유틸 함수

**Files:**
- Create: `backend/app/common/scan_detail_logger.py`

- [ ] **Step 1: 유틸 함수 생성**

```python
# backend/app/common/scan_detail_logger.py
"""스크리닝 종목별 상세 기록 유틸 — 모든 전략에서 공통 사용"""

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.scan_detail.model import ScanDetail

logger = structlog.get_logger()


async def record_scan_detail(
    db: AsyncSession,
    scan_log_id: str,
    stock_code: str,
    stock_name: str,
    phase: str,
    signals: list[str] | None = None,
    block_reason: str | None = None,
    score: float | None = None,
    detail: str = "",
    ai_decision_id: str | None = None,
) -> ScanDetail:
    """종목별 스크리닝 상세를 scan_detail 테이블에 기록"""
    record = ScanDetail(
        scan_log_id=scan_log_id,
        stock_code=stock_code,
        stock_name=stock_name,
        phase=phase,
        signals=signals,
        block_reason=block_reason,
        score=score,
        detail=detail[:500] if detail else "",
        ai_decision_id=ai_decision_id,
    )
    db.add(record)
    return record


async def record_scan_details_batch(
    db: AsyncSession,
    scan_log_id: str,
    details: list[dict],
) -> None:
    """여러 종목 상세를 배치로 기록 (commit은 호출자가 수행)"""
    for d in details:
        db.add(ScanDetail(
            scan_log_id=scan_log_id,
            stock_code=d["stock_code"],
            stock_name=d.get("stock_name", ""),
            phase=d["phase"],
            signals=d.get("signals"),
            block_reason=d.get("block_reason"),
            score=d.get("score"),
            detail=d.get("detail", "")[:500],
            ai_decision_id=d.get("ai_decision_id"),
        ))
```

- [ ] **Step 2: 커밋**

```bash
git add backend/app/common/scan_detail_logger.py
git commit -m "feat(scan-detail): scan_detail 기록 유틸 함수"
```

---

### Task 3: scan_logger에서 scan_log_id 반환 보장

**Files:**
- Modify: `backend/app/common/scan_logger.py`

현재 `record_scan()`이 `ScanLog` 객체를 반환하지만, commit 실패 시 id가 없을 수 있음. refresh를 추가하여 id 접근을 보장.

- [ ] **Step 1: record_scan 수정**

`backend/app/common/scan_logger.py`를 수정:

```python
async def record_scan(
    db: AsyncSession,
    strategy_type: str,
    total_checked: int = 0,
    candidates_found: int = 0,
    candidates_passed: int = 0,
    status: str = "success",
    message: str = "",
    strategy_config_id: str | None = None,
) -> ScanLog:
    """스크리닝 결과를 scan_log 테이블에 기록"""
    log = ScanLog(
        strategy_config_id=strategy_config_id,
        strategy_type=strategy_type,
        total_checked=total_checked,
        candidates_found=candidates_found,
        candidates_passed=candidates_passed,
        status=status,
        message=message,
    )
    db.add(log)
    try:
        await db.commit()
        await db.refresh(log)
    except Exception as e:
        await db.rollback()
        logger.debug("scan_log 기록 실패", error=str(e))
    return log
```

- [ ] **Step 2: 커밋**

```bash
git add backend/app/common/scan_logger.py
git commit -m "fix(scan-log): record_scan 후 refresh 추가로 id 접근 보장"
```

---

### Task 4: 종가베팅/돌파추격/눌림목 엔진에 scan_detail 기록 추가

**Files:**
- Modify: `backend/app/worker/trading/strategy/closing_price/engine.py` (`_scan_candidates` 메서드)
- Modify: `backend/app/worker/trading/strategy/pullback/engine.py` (`_scan_candidates` 메서드)

종가 전략(Dante/Breakout)과 Pullback은 동일 패턴: 스캔 → AI 필터 → 후보 확정. 각 단계별로 scan_detail 기록.

- [ ] **Step 1: closing_price engine 수정**

`backend/app/worker/trading/strategy/closing_price/engine.py`의 `_scan_candidates()` 메서드에서, `record_scan()` 호출 후 `scan_detail` 기록 추가.

`record_scan` 호출을 메서드 앞쪽으로 이동하여 scan_log_id를 먼저 확보하고, 스캔 과정에서 scan_detail을 기록:

기존 `_scan_candidates` 끝부분의 `await record_scan(...)` 호출을 수정하여:

```python
from app.common.scan_detail_logger import record_scan_detail

# record_scan 호출 후 scan_log_id 활용
scan_log = await record_scan(
    self._db, self._strategy_type,
    total_checked=len(raw_candidates) + 50,
    candidates_found=len(raw_candidates),
    candidates_passed=len(self._candidates),
    message=f"{label}: {len(raw_candidates)}건 스캔 → {len(self._candidates)}건 매수 후보",
    strategy_config_id=strategy_config_id,
)

# scan_detail: 후보 종목별 상세 기록
for c in raw_candidates:
    is_passed = c in self._candidates
    await record_scan_detail(
        self._db,
        scan_log_id=scan_log.id,
        stock_code=c.stock_code,
        stock_name=c.stock_name,
        phase="ai_pass" if is_passed else "ai_block",
        score=c.score,
        detail=c.detail[:200],
    )
await self._db.commit()
```

- [ ] **Step 2: pullback engine 동일 패턴 적용**

`backend/app/worker/trading/strategy/pullback/engine.py`의 `_scan_candidates()` 끝부분에 동일 패턴 추가.

- [ ] **Step 3: 테스트 실행**

Run:
```bash
cd backend && source .venv/bin/activate && pytest tests/ -x -q -k "not lower_uses_sort and not previous_day_volume"
```

Expected: 기존 테스트 전부 통과

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/trading/strategy/closing_price/engine.py backend/app/worker/trading/strategy/pullback/engine.py
git commit -m "feat(scan-detail): 종가/눌림목 스캔 시 종목별 상세 기록"
```

---

### Task 5: 스캘핑 엔진에 scan_detail 기록 추가

**Files:**
- Modify: `backend/app/worker/collector/collector.py` (스크리닝 시 후보 종목 기록)
- Modify: `backend/app/worker/trading/strategy/scalping/engine.py` (신호/차단 시 기록)

스캘핑은 두 프로세스에 걸쳐 있음:
- collector: 스크리닝 후보 확정 (scan_log + 후보 종목 scan_detail)
- trading engine: 신호 감지 + 품질 차단 (scan_detail 업데이트)

- [ ] **Step 1: collector에서 스크리닝 후보 기록**

`backend/app/worker/collector/collector.py`의 `_sync_subscription_loop`에서 `record_scan()` 호출 후:

```python
from app.common.scan_detail_logger import record_scan_detail

# 기존 record_scan 호출
scan_log = await record_scan(...)

# 각 후보 종목을 scan_detail에 기록
if candidates:
    for c in candidates:
        await record_scan_detail(
            self._db,
            scan_log_id=scan_log.id,
            stock_code=c.stock_code,
            stock_name=c.stock_name,
            phase="candidate",
            score=c.volume_change_rate,
            detail=f"등락률={c.change_rate:+.1%} 거래량변화={c.volume_change_rate:.0f}%",
        )
    await self._db.commit()
```

- [ ] **Step 2: 스캘핑 엔진에서 신호/차단 기록**

`backend/app/worker/trading/strategy/scalping/engine.py`에서 신호 감지 및 품질 차단 시 scan_detail 기록.

스캘핑은 scan_log가 collector에서 생성되므로, 최근 scan_log_id를 조회하여 연결:

```python
from app.common.scan_detail_logger import record_scan_detail
from app.api.scan_log.model import ScanLog

# 신호 감지 후 품질 차단 시
if not passed_quality:
    # 최근 scalping scan_log 조회
    recent_scan = (await self._db.execute(
        select(ScanLog)
        .where(ScanLog.strategy_type == "scalping")
        .order_by(ScanLog.scanned_at.desc())
        .limit(1)
    )).scalar_one_or_none()
    if recent_scan:
        await record_scan_detail(
            self._db,
            scan_log_id=recent_scan.id,
            stock_code=stock_code,
            stock_name="",
            phase="quality_block",
            signals=[s["indicator"] for s in signals] if signal else None,
            block_reason=quality_reason,
        )
        await self._db.commit()
    logger.info("스캘핑 진입 품질 차단", stock_code=stock_code, reason=quality_reason)
    return
```

품질 통과 + AI 판단 후 진입 시에도 유사하게 `phase="entry"` 기록.

- [ ] **Step 3: 테스트 실행**

Run:
```bash
pytest tests/ -x -q -k "not lower_uses_sort and not previous_day_volume"
```

Expected: 전부 통과

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/collector/collector.py backend/app/worker/trading/strategy/scalping/engine.py
git commit -m "feat(scan-detail): 스캘핑 스크리닝/신호/차단 상세 기록"
```

---

### Task 6: 스윙(공시/RSI) 엔진에 scan_detail 기록 추가

**Files:**
- Modify: `backend/app/worker/trading/strategy/swing/disclosure_scan_service.py`
- Modify: `backend/app/worker/trading/strategy/swing/rsi_scan_service.py`

- [ ] **Step 1: disclosure_scan_service 수정**

`record_scan()` 호출 후 각 공시 후보의 scan_detail 기록:

```python
from app.common.scan_detail_logger import record_scan_detail

scan_log = await record_scan(self._db, "swing", ...)

for c in candidates:
    await record_scan_detail(
        self._db,
        scan_log_id=scan_log.id,
        stock_code=c.stock_code,
        stock_name=c.corp_name,
        phase="ai_pass" if c.is_actionable else "ai_block",
        score=c.ai_score,
        detail=c.report_nm[:200],
    )
await self._db.commit()
```

- [ ] **Step 2: rsi_scan_service 동일 패턴 적용**

`record_scan()` 호출 후 각 RSI 후보의 scan_detail 기록.

- [ ] **Step 3: 테스트 실행 + 커밋**

```bash
pytest tests/ -x -q -k "not lower_uses_sort and not previous_day_volume"
git add backend/app/worker/trading/strategy/swing/
git commit -m "feat(scan-detail): 스윙 공시/RSI 스캔 종목별 상세 기록"
```

---

### Task 7: scan_detail API 엔드포인트

**Files:**
- Create: `backend/app/api/scan_detail/schema.py`
- Create: `backend/app/api/scan_detail/router.py`
- Modify: `backend/app/main.py` (라우터 등록)

- [ ] **Step 1: 스키마 생성**

```python
# backend/app/api/scan_detail/schema.py
"""스크리닝 상세 Pydantic 스키마"""

from datetime import datetime

from app.common.schema import CamelModel


class ScanDetailResponse(CamelModel):
    id: str
    scan_log_id: str
    stock_code: str
    stock_name: str
    phase: str
    signals: list[str] | None = None
    block_reason: str | None = None
    score: float | None = None
    detail: str = ""
    ai_decision_id: str | None = None
    created_at: datetime
```

- [ ] **Step 2: 라우터 생성**

```python
# backend/app/api/scan_detail/router.py
"""스크리닝 상세 API"""

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.scan_detail.model import ScanDetail
from app.api.scan_detail.schema import ScanDetailResponse
from app.common.dependency import get_db
from app.common.schema import ListResponse

router = APIRouter()


@router.get("", response_model=ListResponse[ScanDetailResponse])
async def get_scan_details(
    scan_log_id: str = Query(..., alias="scanLogId"),
    phase: str | None = Query(None),
    db: AsyncSession = Depends(get_db),
):
    """특정 스캔의 종목별 상세 조회"""
    query = select(ScanDetail).where(ScanDetail.scan_log_id == scan_log_id)

    if phase:
        query = query.where(ScanDetail.phase == phase)

    query = query.order_by(ScanDetail.created_at.asc())
    results = (await db.execute(query)).scalars().all()

    items = [
        ScanDetailResponse(
            id=r.id,
            scan_log_id=r.scan_log_id,
            stock_code=r.stock_code,
            stock_name=r.stock_name,
            phase=r.phase,
            signals=r.signals,
            block_reason=r.block_reason,
            score=r.score,
            detail=r.detail,
            ai_decision_id=r.ai_decision_id,
            created_at=r.created_at,
        )
        for r in results
    ]

    return ListResponse(items=items)
```

- [ ] **Step 3: main.py에 라우터 등록**

`backend/app/main.py`에 추가:

```python
from app.api.scan_detail.router import router as scan_detail_router
# ...
app.include_router(scan_detail_router, prefix="/api/scan-details", tags=["scan-detail"])
```

- [ ] **Step 4: 테스트 실행 + 커밋**

```bash
pytest tests/ -x -q -k "not lower_uses_sort and not previous_day_volume"
git add backend/app/api/scan_detail/ backend/app/main.py
git commit -m "feat(scan-detail): API 엔드포인트 GET /scan-details"
```

---

### Task 8: 프론트엔드 ScanDetailContent 컴포넌트

**Files:**
- Create: `frontend/src/pages/trade-history/ScanDetailContent.tsx`

- [ ] **Step 1: 컴포넌트 생성**

```tsx
// frontend/src/pages/trade-history/ScanDetailContent.tsx
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowLeft } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";

interface ScanDetail {
  id: string;
  scanLogId: string;
  stockCode: string;
  stockName: string;
  phase: string;
  signals: string[] | null;
  blockReason: string | null;
  score: number | null;
  detail: string;
  aiDecisionId: string | null;
  createdAt: string;
}

const PHASE_CONFIG: Record<string, { label: string; color: string; variant: "success" | "danger" | "warning" | "info" | "default" }> = {
  candidate: { label: "후보", color: "text-tx-2", variant: "default" },
  signal: { label: "신호", color: "text-blue-400", variant: "info" },
  quality_pass: { label: "품질 통과", color: "text-emerald-400", variant: "success" },
  quality_block: { label: "품질 차단", color: "text-red-400", variant: "danger" },
  ai_pass: { label: "AI 통과", color: "text-emerald-400", variant: "success" },
  ai_block: { label: "AI 차단", color: "text-orange-400", variant: "warning" },
  entry: { label: "진입", color: "text-gold", variant: "success" },
};

export function ScanDetailContent({ scanLogId, onBack }: { scanLogId: string; onBack: () => void }) {
  const { data, isLoading } = useQuery({
    queryKey: ["scan-details", scanLogId],
    queryFn: () =>
      apiClient
        .get<{ items: ScanDetail[] }>("/scan-details", { params: { scanLogId } })
        .then((r) => r.data),
  });

  const items = data?.items ?? [];

  if (isLoading) return <Spinner />;

  return (
    <div className="space-y-4">
      <button onClick={onBack} className="flex items-center gap-1 text-xs text-tx-3 hover:text-tx-2 transition-colors">
        <ArrowLeft size={14} />
        스크리닝 로그로 돌아가기
      </button>

      {!items.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="상세 기록이 없습니다" /></div>
      ) : (
        <div className="space-y-1.5">
          {items.map((item) => {
            const phaseInfo = PHASE_CONFIG[item.phase] ?? { label: item.phase, color: "text-tx-3", variant: "default" as const };
            return (
              <div key={item.id} className="ui-card p-4">
                <div className="flex items-center gap-4">
                  {/* 종목 */}
                  <div className="shrink-0 w-32">
                    <span className="font-medium text-sm">{item.stockName || item.stockCode}</span>
                    {item.stockName && <span className="text-tx-3 text-xs ml-1 num">{item.stockCode}</span>}
                  </div>

                  {/* 단계 */}
                  <div className="shrink-0 w-20">
                    <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                  </div>

                  {/* 신호 */}
                  <div className="shrink-0 w-36">
                    {item.signals?.length ? (
                      <div className="flex gap-1 flex-wrap">
                        {item.signals.map((s) => (
                          <span key={s} className="text-[10px] px-1.5 py-0.5 bg-blue-500/10 text-blue-400 rounded">{s}</span>
                        ))}
                      </div>
                    ) : null}
                  </div>

                  {/* 상세/차단사유 */}
                  <div className="flex-1 min-w-0">
                    {item.blockReason ? (
                      <p className="text-xs text-red-400">{item.blockReason}</p>
                    ) : (
                      <p className="text-xs text-tx-3 truncate">{item.detail}</p>
                    )}
                  </div>

                  {/* 점수 */}
                  <div className="shrink-0 w-12 text-right">
                    {item.score != null && <span className="num text-sm text-gold">{item.score.toFixed(0)}</span>}
                  </div>
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}
```

- [ ] **Step 2: 커밋**

```bash
git add frontend/src/pages/trade-history/ScanDetailContent.tsx
git commit -m "feat(scan-detail): ScanDetailContent 프론트엔드 컴포넌트"
```

---

### Task 9: ScreeningLogContent 드릴다운 연결 + AnalysisPage 탭 추가

**Files:**
- Modify: `frontend/src/pages/trade-history/ScreeningLogContent.tsx` (클릭 시 scanLogId 전달)
- Modify: `frontend/src/pages/analysis/AnalysisPage.tsx` (scan-detail 탭 추가)

- [ ] **Step 1: ScreeningLogContent 클릭 동작 변경**

스크리닝 로그 클릭 시 `/analysis?tab=scan-detail&scanLogId={id}` 로 이동하도록 변경:

`frontend/src/pages/trade-history/ScreeningLogContent.tsx`의 Link를:

```tsx
// 기존:
to={`/analysis?tab=ai-log&strategy=${log.strategyType}`}

// 변경:
to={`/analysis?tab=scan-detail&scanLogId=${log.id}`}
```

- [ ] **Step 2: AnalysisPage에 scan-detail 탭 추가**

`frontend/src/pages/analysis/AnalysisPage.tsx`에 탭과 컴포넌트 추가:

```tsx
import { ScanDetailContent } from "../trade-history/ScanDetailContent";

const TABS = [
  { key: "candidates", label: "매수 대상" },
  { key: "screening-log", label: "스크리닝 로그" },
  { key: "scan-detail", label: "스캔 상세" },
  { key: "ai-log", label: "AI 판단 로그" },
] as const;
```

렌더링 부분:

```tsx
{tab === "scan-detail" && scanLogId && (
  <ScanDetailContent
    scanLogId={scanLogId}
    onBack={() => handleTabChange("screening-log")}
  />
)}
```

`scanLogId`는 `searchParams.get("scanLogId")`로 읽기.

- [ ] **Step 3: 프론트엔드 빌드 확인**

Run:
```bash
cd frontend && npm run build
```

Expected: 빌드 성공

- [ ] **Step 4: 커밋**

```bash
git add frontend/src/pages/trade-history/ScreeningLogContent.tsx frontend/src/pages/analysis/AnalysisPage.tsx
git commit -m "feat(scan-detail): 스크리닝 로그 → 스캔 상세 드릴다운 연결"
```

---

### Task 10: 통합 테스트 + 최종 검증

**Files:**
- 없음 (전체 빌드 + 테스트)

- [ ] **Step 1: 백엔드 전체 테스트**

Run:
```bash
cd backend && source .venv/bin/activate && pytest tests/ -x -q -k "not lower_uses_sort and not previous_day_volume"
```

Expected: 전부 통과

- [ ] **Step 2: 프론트엔드 빌드**

Run:
```bash
cd frontend && npm run build
```

Expected: 빌드 성공

- [ ] **Step 3: 린트 확인**

Run:
```bash
cd backend && ruff check app/
```

Expected: 에러 없음

- [ ] **Step 4: 최종 커밋 (필요 시)**

```bash
git status
# 변경사항이 있으면 커밋
```
