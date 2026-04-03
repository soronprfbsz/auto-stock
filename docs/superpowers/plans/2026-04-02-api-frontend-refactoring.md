# API/미들웨어 + 프론트엔드 리팩토링 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 백엔드 API 레이어 + 프론트엔드의 중복 제거, 데드 코드 정리, 공통 유틸 추출, 패턴 통일

**Architecture:** 백엔드 KIS 팩토리/stock 이름 유틸 공통화, 프론트엔드 공유 컴포넌트/유틸 추출

**Tech Stack:** Python 3.13/FastAPI, React/TypeScript, TanStack Query

---

## 파일 구조

| 변경 | 파일 | 역할 |
|------|------|------|
| Create | `backend/app/common/kis_factory.py` | KIS 클라이언트 팩토리 (중복 제거) |
| Create | `frontend/src/shared/lib/pnl-color.ts` | 손익 색상 유틸 |
| Modify | `backend/app/api/portfolio/service.py` | KIS 팩토리 사용 + 중복 제거 |
| Modify | `backend/app/api/trade/router.py` | KIS 팩토리 사용 |
| Modify | `backend/app/api/ai_log/router.py` | stock 이름 로딩 공통화 |
| Modify | `backend/app/api/setting/repository.py` | 미사용 메서드 제거 |
| Delete | `backend/app/api/dashboard/repository.py` | 미사용 파일 |
| Modify | `frontend/src/widgets/performance-summary/PerformanceSummary.tsx` | as any 제거 |
| Modify | `frontend/src/entities/portfolio/model.ts` | realizedProfit 타입 추가 |
| Modify | 프론트엔드 여러 파일 | pnl-color 유틸 적용 |

---

### Task 1: KIS 클라이언트 팩토리 추출 (백엔드)

**Files:**
- Create: `backend/app/common/kis_factory.py`
- Modify: `backend/app/api/portfolio/service.py`
- Modify: `backend/app/api/trade/router.py`
- Modify: `backend/app/api/stock/service.py`

동일한 KIS 초기화 패턴이 6곳 이상 반복됨:
```python
mode = await get_trading_mode(redis_client)
auth = KisAuth(redis_client=redis_client, mode=mode)
kis_stock = KisDomesticStock(KisRestClient(auth))
```

- [ ] **Step 1: `kis_factory.py` 생성**

```python
# backend/app/common/kis_factory.py
"""KIS 클라이언트 팩토리 — 반복되는 초기화 패턴 공통화"""

import redis.asyncio as aioredis

from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient


async def create_kis_stock(redis_client: aioredis.Redis) -> KisDomesticStock:
    """현재 거래 모드에 맞는 KisDomesticStock 인스턴스 생성"""
    mode = await get_trading_mode(redis_client)
    auth = KisAuth(redis_client=redis_client, mode=mode)
    return KisDomesticStock(KisRestClient(auth))
```

- [ ] **Step 2: portfolio/service.py의 중복 KIS 초기화 교체**

`get_balance()`, `get_today_trades()`, `get_recent_executions()`, `get_holdings_detail()`에서 3줄 패턴을 `create_kis_stock(redis_client)` 1줄로 교체.

- [ ] **Step 3: trade/router.py의 fix-stock-names 엔드포인트 교체**
- [ ] **Step 4: 테스트 실행 + 커밋**

---

### Task 2: 백엔드 데드 코드 제거

**Files:**
- Delete: `backend/app/api/dashboard/repository.py`
- Modify: `backend/app/api/setting/repository.py`
- Modify: `backend/app/api/dashboard/service.py`

- [ ] **Step 1: dashboard/repository.py 삭제** — 전체 미사용
- [ ] **Step 2: setting/repository.py에서 `deactivate_other_strategy_configs()` 메서드 제거** — 미호출
- [ ] **Step 3: dashboard/service.py에서 미사용 `trading_mode` 반환값 제거**
- [ ] **Step 4: 테스트 실행 + 커밋**

---

### Task 3: stock 이름 로딩 패턴 공통화 (백엔드)

**Files:**
- Modify: `backend/app/common/stock_resolver.py`
- Modify: `backend/app/api/ai_log/router.py`
- Modify: `backend/app/api/trade/service.py`

`_load_stock_names(db)` / `_load_stock_name_map()` 가 3곳에 중복.

- [ ] **Step 1: stock_resolver.py에 `load_stock_name_map()` 함수 추가**

```python
async def load_stock_name_map(db: AsyncSession) -> dict[str, str]:
    """stock 테이블에서 stock_code→stock_name 매핑 로드"""
    result = await db.execute(select(Stock.stock_code, Stock.stock_name))
    return {row.stock_code: row.stock_name for row in result.all()}
```

- [ ] **Step 2: trade/service.py의 `_load_stock_name_map()` 제거 → `load_stock_name_map()` import**
- [ ] **Step 3: ai_log/router.py의 `_load_stock_names()` 제거 → `load_stock_name_map()` import**
- [ ] **Step 4: 테스트 실행 + 커밋**

---

### Task 4: 프론트엔드 타입 정리 + as any 제거

**Files:**
- Modify: `frontend/src/entities/portfolio/model.ts`
- Modify: `frontend/src/widgets/performance-summary/PerformanceSummary.tsx`

- [ ] **Step 1: TodayTradesSummary에 realizedProfit 필드 추가**

```typescript
export interface TodayTradesSummary {
    buyCount: number;
    sellCount: number;
    buyAmount: number;
    sellAmount: number;
    totalCount: number;
    realizedProfit: number;  // 추가
}
```

- [ ] **Step 2: PerformanceSummary에서 `as any` 제거**

```typescript
// 이전: const realizedProfit = (todayData as any)?.realizedProfit ?? 0;
// 수정:
const realizedProfit = todayData?.realizedProfit ?? 0;
```

- [ ] **Step 3: TS 빌드 확인 + 커밋**

---

### Task 5: 프론트엔드 PnL 색상 유틸 추출 + 적용

**Files:**
- Create: `frontend/src/shared/lib/pnl-color.ts`
- Modify: 5+ 파일에서 중복 삼항 연산자 교체

PnL 색상 로직이 5곳 이상에서 중복:
```typescript
const color = val > 0 ? "c-up" : val < 0 ? "c-down" : "text-tx-2";
```

- [ ] **Step 1: `pnl-color.ts` 생성**

```typescript
export function getPnlClass(value: number, neutral = ""): string {
  if (value > 0) return "c-up";
  if (value < 0) return "c-down";
  return neutral;
}
```

- [ ] **Step 2: HoldingsSummary, PortfolioSummary, HoldingsPage, TodaySummary, StatsContent에서 교체**
- [ ] **Step 3: TS 빌드 확인 + 커밋**

---

### Task 6: 프론트엔드 미사용 import + 파일 정리

**Files:**
- Modify: `frontend/src/pages/holdings/HoldingsPage.tsx` (미사용 import)
- Delete: 미사용 `.tsx` 파일 확인 후 제거
- Modify: `frontend/src/pages/strategy/DisclosureContent.tsx` (더 이상 사용 안 함)

- [ ] **Step 1: HoldingsPage에서 미사용 import 제거**
- [ ] **Step 2: DisclosureContent.tsx가 사용되는지 확인 후 제거 (BuyCandidatesContent로 대체됨)**
- [ ] **Step 3: TS 빌드 확인 + 커밋**

---

### Task 7: 최종 검증 + 푸시

- [ ] **Step 1: 백엔드 전체 테스트**
- [ ] **Step 2: 프론트엔드 빌드**
- [ ] **Step 3: 최종 커밋 + 푸시**
