# Convention Compliance Refactoring - Design Spec

**Date**: 2026-04-10
**Scope**: 백엔드 + 프론트엔드 전체 코드를 컨벤션에 맞게 리팩토링
**접근법**: 레이어별 순차 (백엔드 먼저 → 프론트엔드)
**테스트**: 이번 사이클에서 제외 (구조 리팩토링만, 테스트는 별도 사이클)

---

## Phase 1: 백엔드 구조 리팩토링

### 1-1. 디렉토리 구조 변환: api/ → domains/

컨벤션에서 도메인별 코드는 `domains/{name}/` 하위에 위치해야 한다.

**변경 매핑:**

| 현재 | 변경 |
|------|------|
| `app/api/ai_log/` | `app/domains/ai_log/` |
| `app/api/dashboard/` | `app/domains/dashboard/` |
| `app/api/disclosure/` | `app/domains/disclosure/` |
| `app/api/portfolio/` | `app/domains/portfolio/` |
| `app/api/scan_detail/` | `app/domains/scan_detail/` |
| `app/api/scan_log/` | `app/domains/scan_log/` |
| `app/api/screener/` | `app/domains/screener/` |
| `app/api/setting/` | `app/domains/setting/` |
| `app/api/stock/` | `app/domains/stock/` |
| `app/api/system/` | `app/domains/system/` |
| `app/api/trade/` | `app/domains/trade/` |

### 1-2. 파일명 통일 (단수 → 복수)

컨벤션에서 도메인 파일은 복수형을 사용한다.

| 현재 | 변경 |
|------|------|
| `router.py` | `routers.py` |
| `service.py` | `services.py` |
| `repository.py` | `repositories.py` |
| `schema.py` | `schemas.py` |
| `model.py` | `models.py` |

모든 도메인(11개)에 일괄 적용.

### 1-3. common/ 하위구조 정리

현재 `common/`은 플랫 파일 구조이고, 미들웨어는 `app/middleware/`에 별도로 존재한다.
컨벤션에 따라 `common/` 하위를 서브디렉토리로 정리하고, 미들웨어를 통합한다.

**변경 후 common/ 구조:**

```
common/
├── __init__.py
├── config.py              # 환경 설정 (유지)
├── database.py            # DB 엔진, 세션 (유지)
├── dependency.py          # FastAPI 의존성 (유지)
├── schema.py              # 공통 Pydantic 스키마 (유지)
├── middlewares/            # app/middleware/ 에서 이동
│   ├── __init__.py
│   ├── error_handler.py
│   ├── logging.py
│   └── request_id.py
├── exceptions/            # exception.py → 디렉토리화
│   ├── __init__.py
│   └── base.py
├── models/                # 공통 Base, Mixin
│   └── __init__.py
├── logging/               # 비즈니스 로깅 (도메인 로거)
│   ├── __init__.py
│   ├── ai_decision_logger.py
│   ├── scan_logger.py
│   └── scan_detail_logger.py
├── market/                # 시장 운영 관련
│   ├── __init__.py
│   ├── hours.py           # ← market_hours.py
│   ├── calendar.py        # ← trading_calendar.py
│   └── timezone.py        # ← timezone.py
├── stock/                 # 종목 공통 헬퍼
│   ├── __init__.py
│   ├── code.py            # ← stock_code.py
│   └── resolver.py        # ← stock_resolver.py
├── notification/          # 알림 채널
│   ├── __init__.py
│   └── telegram.py
└── utils/                 # 순수 범용 유틸 (분류 안 되는 것만)
    ├── __init__.py
    └── strategy_filter.py
```

**이동 매핑:**

| 현재 위치 | 변경 위치 |
|-----------|-----------|
| `app/middleware/error_handler.py` | `app/common/middlewares/error_handler.py` |
| `app/middleware/logging.py` | `app/common/middlewares/logging.py` |
| `app/middleware/request_id.py` | `app/common/middlewares/request_id.py` |
| `app/common/exception.py` | `app/common/exceptions/base.py` |
| `app/common/ai_decision_logger.py` | `app/common/logging/ai_decision_logger.py` |
| `app/common/scan_logger.py` | `app/common/logging/scan_logger.py` |
| `app/common/scan_detail_logger.py` | `app/common/logging/scan_detail_logger.py` |
| `app/common/market_hours.py` | `app/common/market/hours.py` |
| `app/common/trading_calendar.py` | `app/common/market/calendar.py` |
| `app/common/timezone.py` | `app/common/market/timezone.py` |
| `app/common/stock_code.py` | `app/common/stock/code.py` |
| `app/common/stock_resolver.py` | `app/common/stock/resolver.py` |
| `app/common/telegram.py` | `app/common/notification/telegram.py` |
| `app/common/strategy_filter.py` | `app/common/utils/strategy_filter.py` |
| `app/common/kis_factory.py` | `app/external/kis/factory.py` |

이동 후 `app/middleware/` 디렉토리 삭제.
`seeds.py`는 DB 초기화 용도이므로 `common/` 루트에 유지.

### 1-4. 테스트 디렉토리 미러 구조

컨벤션에서 `tests/`는 `app/` 미러 구조를 따른다.

| 현재 | 변경 |
|------|------|
| `tests/ai_log/` | `tests/domains/ai_log/` |
| `tests/dashboard/` | `tests/domains/dashboard/` |
| `tests/trade/` | `tests/domains/trade/` |
| `tests/system/` | `tests/domains/system/` |
| `tests/screener/` | `tests/domains/screener/` |
| `tests/setting/` | `tests/domains/setting/` |
| `tests/portfolio/` | `tests/domains/portfolio/` |
| `tests/stock/` | `tests/domains/stock/` |
| `tests/common/` | `tests/common/` (유지) |
| `tests/engine/` | `tests/worker/trading/` |
| `tests/trading_engine/` | `tests/worker/trading/` (engine과 병합) |
| `tests/exit_rules/` | `tests/worker/trading/exit/` |
| `tests/swing/` | `tests/worker/trading/strategy/swing/` |
| `tests/data_collector/` | `tests/worker/collector/` |
| `tests/external/` | `tests/external/` (유지) |
| `tests/kis_client/` | `tests/external/kis/` |

### 1-5. 누락된 도메인 파일 보충

서비스/리포지토리가 없는 도메인에 최소 뼈대를 추가한다.

| 도메인 | 추가 파일 |
|--------|-----------|
| `dashboard` | `repositories.py` (필요시 `models.py`) |
| `disclosure` | `services.py` |
| `scan_detail` | `services.py`, `repositories.py` |
| `scan_log` | `services.py`, `repositories.py` |
| `screener` | `screener.py` → `services.py`로 리네임, `schemas.py` 추가 |
| `system` | `services.py` (필요시 `models.py`) |

라우터에서 직접 DB 접근하는 로직이 있다면 service/repository 계층으로 분리.

### 1-6. 최상위 모듈 의존성 규칙

추후 worker/external 분리를 대비하여 의존 방향을 명시한다.

```
app/
├── domains/    → common, external 의존 가능
├── worker/     → common, external 의존 가능. domains 의존 금지
├── external/   → common만 의존 가능
├── common/     → 외부 의존 없음 (최하위)
└── main.py
```

이 규칙을 `convention-backend.md`와 `architecture.md`에 추가.

현재 worker → domains 의존이 있다면 common 또는 external로 이동하여 의존 방향을 수정.

### 1-7. import 전체 업데이트

위 모든 변경에 따라 전체 import 경로를 업데이트한다.

- `app.api.{domain}` → `app.domains.{domain}`
- `app.middleware.` → `app.common.middlewares.`
- `app.common.exception` → `app.common.exceptions.base`
- `app.common.{util}` → `app.common.utils.{util}`
- 도메인 파일명 변경에 따른 모듈 경로 (`.router` → `.routers` 등)
- Alembic 마이그레이션 파일 내 모델 import 경로
- main.py의 라우터 import 및 등록
- conftest.py, 테스트 파일의 import

### 1-8. 검증

각 단계 후:
- `ruff check app/ tests/ && ruff format app/ tests/` (린트)
- `pytest tests/ -v` (기존 테스트 통과)
- `alembic upgrade head` (마이그레이션 정상)

---

## Phase 2: 프론트엔드 구조 리팩토링

### 2-1. 모든 슬라이스에 index.ts 추가

FSD 컨벤션에서 각 슬라이스는 `index.ts`를 통해 public API만 노출해야 한다.

**대상**: entities(5), features(6), widgets(14) — 총 25개 슬라이스

**예시:**
```typescript
// entities/stock/index.ts
export { stockApi } from "./api";
export type { WatchedStock, StockPrice, ChartPoint } from "./model";
export { default as StockPriceCard } from "./ui/StockPriceCard";
```

모든 외부 import를 index.ts 경유로 변경:
```typescript
// 변경 전
import { stockApi } from "@/entities/stock/api";
import StockPriceCard from "@/entities/stock/ui/StockPriceCard";

// 변경 후
import { stockApi, StockPriceCard } from "@/entities/stock";
```

### 2-2. 세그먼트 디렉토리화

현재 플랫 파일(`api.ts`, `model.ts`)을 전부 디렉토리 구조로 변환한다. 일관성 우선.

**변경 패턴:**
```
현재:
  entities/stock/
  ├── api.ts
  ├── model.ts
  └── ui/StockPriceCard.tsx

변경:
  entities/stock/
  ├── api/
  │   └── stockApi.ts
  ├── model/
  │   └── types.ts
  ├── ui/
  │   └── StockPriceCard.tsx
  └── index.ts
```

모든 entities, features 슬라이스에 적용.

### 2-3. shared 정리

훅이 `lib/`에 혼재되어 있으므로 `hooks/`로 이동한다.

| 현재 | 변경 |
|------|------|
| `shared/lib/useStrategyFilter.ts` | `shared/hooks/useStrategyFilter.ts` |

### 2-4. 빈 슬라이스 및 잔여 파일 정리

삭제 대상:
- `widgets/ai-decision-detail/` (비어있음)
- `widgets/profit-chart/` (비어있음)
- `widgets/real-time-ticker/` (비어있음)
- `features/setting/edit-ai-config/` (비어있음)
- `features/setting/edit-trading-rule/` (비어있음)
- `pages/.tsx` (빈 파일)

### 2-5. import 전체 업데이트

- 모든 직접 경로 import → index.ts 경유로 변경
- 세그먼트 디렉토리화에 따른 내부 경로 업데이트
- `shared/lib/useStrategyFilter` → `shared/hooks/useStrategyFilter`

### 2-6. 검증

각 단계 후:
- `npx tsc -b` (타입체크)
- `npm run build` (빌드)
- `npm run lint` (린트)

---

## 컨벤션 문서 업데이트

리팩토링과 함께 다음 컨벤션 문서를 업데이트한다:

1. **convention-backend.md**: 최상위 모듈 의존성 규칙(1-6) 추가
2. **architecture.md**: 의존성 방향 다이어그램에 worker/external 규칙 추가
3. **convention-project-structure (backend)**: `domains/` 구조 재확인

---

## 작업 순서 요약

```
Phase 1 — 백엔드 (브랜치: refactor/backend-convention)
  Step 1: api/ → domains/ 디렉토리 이동 + 파일명 복수형 통일
  Step 2: common/ 하위구조 정리 + middleware/ 통합
  Step 3: 누락 도메인 파일 보충 + 의존성 방향 정리
  Step 4: tests/ 미러 구조 정리
  Step 5: import 전체 업데이트 + 검증
  Step 6: 컨벤션 문서 업데이트

Phase 2 — 프론트엔드 (브랜치: refactor/frontend-convention)
  Step 1: 빈 슬라이스/파일 정리
  Step 2: 세그먼트 디렉토리화
  Step 3: index.ts 추가 + import 변경
  Step 4: shared 정리 (훅 이동)
  Step 5: 검증
```

---

## 범위 외 (이번 사이클에서 제외)

- 테스트 작성 (별도 사이클)
- URL prefix 버저닝 (컨벤션 `/api/`로 확정)
- worker/external 내부 구조 리팩토링 (의존 방향만 정리)
- Zustand store 구현 (현재 미사용이면 추가하지 않음)
