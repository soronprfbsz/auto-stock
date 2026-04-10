# Convention Compliance Refactoring Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 백엔드/프론트엔드 전체 코드를 확립된 컨벤션에 맞게 구조 리팩토링한다.

**Architecture:** Phase 1(백엔드)에서 `api/` → `domains/` 이동, 파일명 통일, `common/` 재구조화, 테스트 미러링을 수행한다. Phase 2(프론트엔드)에서 FSD 슬라이스에 `index.ts` 추가, 세그먼트 디렉토리화, 빈 슬라이스 정리를 수행한다. 각 Phase는 독립 브랜치에서 진행하며, 기존 테스트/빌드 통과를 검증한 후 머지한다.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, React, TypeScript, Vite

**Spec:** `docs/superpowers/specs/2026-04-10-convention-compliance-refactoring-design.md`

---

## Phase 1: Backend Refactoring

---

### Task 1: 브랜치 생성 + api/ → domains/ 디렉토리 이동

**Files:**
- Move: `backend/app/api/*` → `backend/app/domains/*`

- [ ] **Step 1: 리팩토링 브랜치 생성**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git checkout -b refactor/backend-convention
```

- [ ] **Step 2: api/ → domains/ 디렉토리 이동**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/app
mkdir -p domains
# 11개 도메인 + __init__.py 이동
git mv api/__init__.py domains/__init__.py
git mv api/ai_log domains/ai_log
git mv api/dashboard domains/dashboard
git mv api/disclosure domains/disclosure
git mv api/portfolio domains/portfolio
git mv api/scan_detail domains/scan_detail
git mv api/scan_log domains/scan_log
git mv api/screener domains/screener
git mv api/setting domains/setting
git mv api/stock domains/stock
git mv api/system domains/system
git mv api/trade domains/trade
rmdir api  # 빈 디렉토리 제거 (git mv 후 남을 수 있음)
```

- [ ] **Step 3: 커밋**

```bash
git add -A && git commit -m "refactor(backend): api/ → domains/ 디렉토리 이동"
```

---

### Task 2: 도메인 파일명 복수형 통일

**Files:**
- Rename: 모든 `domains/*/router.py` → `routers.py`, `service.py` → `services.py`, `repository.py` → `repositories.py`, `schema.py` → `schemas.py`, `model.py` → `models.py`

- [ ] **Step 1: 모든 도메인에서 파일명 일괄 리네임**

아래 스크립트를 `backend/app/` 디렉토리에서 실행:

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/app/domains

# 모든 도메인을 순회하며 단수 → 복수 리네임
for domain in ai_log dashboard disclosure portfolio scan_detail scan_log screener setting stock system trade; do
  [ -f "$domain/router.py" ]     && git mv "$domain/router.py"     "$domain/routers.py"
  [ -f "$domain/service.py" ]    && git mv "$domain/service.py"    "$domain/services.py"
  [ -f "$domain/repository.py" ] && git mv "$domain/repository.py" "$domain/repositories.py"
  [ -f "$domain/schema.py" ]     && git mv "$domain/schema.py"     "$domain/schemas.py"
  [ -f "$domain/model.py" ]      && git mv "$domain/model.py"      "$domain/models.py"
done

# screener의 특수 파일: screener.py → services.py
git mv screener/screener.py screener/services.py

# system의 특수 파일: ws_router.py는 유지 (WebSocket 전용)
# stock의 특수 파일: master_loader.py는 유지
```

- [ ] **Step 2: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(backend): 도메인 파일명 단수→복수형 통일"
```

---

### Task 3: middleware/ → common/middlewares/ 이동

**Files:**
- Move: `backend/app/middleware/*` → `backend/app/common/middlewares/*`
- Delete: `backend/app/middleware/`

- [ ] **Step 1: common/middlewares/ 생성 및 파일 이동**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/app
mkdir -p common/middlewares
git mv middleware/__init__.py common/middlewares/__init__.py
git mv middleware/error_handler.py common/middlewares/error_handler.py
git mv middleware/logging.py common/middlewares/logging.py
git mv middleware/request_id.py common/middlewares/request_id.py
rmdir middleware
```

- [ ] **Step 2: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(backend): middleware/ → common/middlewares/ 이동"
```

---

### Task 4: common/ 하위구조 재편 (logging, market, stock, notification, utils)

**Files:**
- Move: `common/` 내 유틸 파일들 → 의미별 서브디렉토리
- Move: `common/exception.py` → `common/exceptions/base.py`
- Move: `common/kis_factory.py` → `external/kis/factory.py`

- [ ] **Step 1: 서브디렉토리 생성**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/app/common
mkdir -p logging market stock notification utils exceptions models
```

- [ ] **Step 2: exceptions/ 구성**

```bash
git mv exception.py exceptions/base.py
touch exceptions/__init__.py
```

`exceptions/__init__.py` 내용:
```python
from app.common.exceptions.base import (  # noqa: F401
    AiProviderError,
    AiTimeoutError,
    AppException,
    ConflictError,
    KisApiError,
    KisRateLimitedError,
    KisTokenExpiredError,
    NotFoundError,
    StockAlreadyExistsError,
    StockNotFoundError,
    TradeInsufficientFundError,
    TradeNotFoundError,
    TradeRiskLimitError,
    ValidationError,
)
```

이렇게 하면 기존 `from app.common.exception import AppException` → `from app.common.exceptions import AppException`로 변경 가능하고, `from app.common.exceptions.base import AppException`도 동작한다.

- [ ] **Step 3: logging/ 구성**

```bash
git mv ai_decision_logger.py logging/ai_decision_logger.py
git mv scan_logger.py logging/scan_logger.py
git mv scan_detail_logger.py logging/scan_detail_logger.py
touch logging/__init__.py
```

- [ ] **Step 4: market/ 구성**

```bash
git mv market_hours.py market/hours.py
git mv trading_calendar.py market/calendar.py
git mv timezone.py market/timezone.py
touch market/__init__.py
```

- [ ] **Step 5: stock/ 구성**

```bash
git mv stock_code.py stock/code.py
git mv stock_resolver.py stock/resolver.py
touch stock/__init__.py
```

- [ ] **Step 6: notification/ 구성**

```bash
git mv telegram.py notification/telegram.py
touch notification/__init__.py
```

- [ ] **Step 7: utils/ 구성**

```bash
git mv strategy_filter.py utils/strategy_filter.py
touch utils/__init__.py
```

- [ ] **Step 8: models/ __init__.py 생성**

```bash
touch models/__init__.py
```

- [ ] **Step 9: kis_factory → external/kis/factory.py 이동**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/app
git mv common/kis_factory.py external/kis/factory.py
```

- [ ] **Step 10: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(backend): common/ 의미별 서브디렉토리로 재편"
```

---

### Task 5: 전체 import 경로 업데이트 (핵심 태스크)

**Files:**
- Modify: `app.api.` → `app.domains.` 참조하는 모든 파일 (~60개)
- Modify: `app.middleware.` → `app.common.middlewares.` 참조하는 파일
- Modify: `app.common.exception` → `app.common.exceptions` 참조하는 파일
- Modify: `app.common.{util}` → `app.common.{subdir}.{file}` 참조하는 파일
- Modify: `app.common.kis_factory` → `app.external.kis.factory` 참조하는 파일
- Modify: 도메인 내부 `.router` → `.routers` 등 모듈 참조

이 태스크는 양이 많으므로 카테고리별로 나누어 진행한다.

- [ ] **Step 1: app.api → app.domains 일괄 치환**

`backend/` 디렉토리에서:

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
# 모든 Python 파일에서 from app.api. → from app.domains. 치환
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.api\./from app.domains./g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/import app\.api\./import app.domains./g' {} +
```

영향 파일: main.py, bootstrap.py, database.py(import_models), 모든 도메인 내부 파일, worker 18개 파일, 테스트 4개 파일

- [ ] **Step 2: 도메인 모듈명 단수→복수 치환**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend

# .router → .routers (import 문에서)
find app/ tests/ -name "*.py" -exec sed -i 's/\.router import/\.routers import/g' {} +
# .service → .services
find app/ tests/ -name "*.py" -exec sed -i 's/\.service import/\.services import/g' {} +
# .repository → .repositories
find app/ tests/ -name "*.py" -exec sed -i 's/\.repository import/\.repositories import/g' {} +
# .schema → .schemas
find app/ tests/ -name "*.py" -exec sed -i 's/\.schema import/\.schemas import/g' {} +
# .model → .models (주의: 정확한 패턴으로)
find app/ tests/ -name "*.py" -exec sed -i 's/\.model import/\.models import/g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/\.model  #/\.models  #/g' {} +
```

**주의사항:**
- `app.common.schema`(공통 스키마)는 변경 대상이 아님 — `app.domains.`로 시작하는 라인에서만 치환됨 (Step 1에서 이미 `app.domains.`로 바뀐 라인만 매칭)
- `app.external.kis.models`는 이미 복수형이므로 영향 없음
- `import app.domains.{domain}.model  # noqa` 패턴(database.py)도 처리해야 함

실제로는 더 정확한 치환이 필요할 수 있다. sed 실행 후 수동 검증 필수.

- [ ] **Step 3: screener 특수 파일 import 수정**

screener의 `screener.py` → `services.py`로 리네임했으므로:

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
# screener.screener → screener.services
find app/ tests/ -name "*.py" -exec sed -i 's/screener\.screener import/screener.services import/g' {} +
```

- [ ] **Step 4: middleware import 치환**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.middleware\./from app.common.middlewares./g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/import app\.middleware\./import app.common.middlewares./g' {} +
```

영향 파일: `app/main.py`, `app/bootstrap.py`

- [ ] **Step 5: common/exception → common/exceptions 치환**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.exception import/from app.common.exceptions import/g' {} +
```

`exceptions/__init__.py`에서 re-export하므로 기존과 동일하게 동작한다.

- [ ] **Step 6: common 유틸 파일 import 치환**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend

# market 관련
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.market_hours/from app.common.market.hours/g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.trading_calendar/from app.common.market.calendar/g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.timezone/from app.common.market.timezone/g' {} +

# stock 관련
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.stock_code/from app.common.stock.code/g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.stock_resolver/from app.common.stock.resolver/g' {} +

# notification
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.telegram/from app.common.notification.telegram/g' {} +

# logging
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.ai_decision_logger/from app.common.logging.ai_decision_logger/g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.scan_detail_logger/from app.common.logging.scan_detail_logger/g' {} +
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.scan_logger/from app.common.logging.scan_logger/g' {} +

# utils
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.strategy_filter/from app.common.utils.strategy_filter/g' {} +

# kis_factory → external
find app/ tests/ -name "*.py" -exec sed -i 's/from app\.common\.kis_factory/from app.external.kis.factory/g' {} +
```

- [ ] **Step 7: 수동 검증 — 누락된 import 없는지 확인**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend

# 아직 old 경로가 남아있는지 확인
grep -rn "from app\.api\." app/ tests/ --include="*.py"
grep -rn "from app\.middleware\." app/ tests/ --include="*.py"
grep -rn "from app\.common\.exception " app/ tests/ --include="*.py"
grep -rn "from app\.common\.market_hours" app/ tests/ --include="*.py"
grep -rn "from app\.common\.trading_calendar" app/ tests/ --include="*.py"
grep -rn "from app\.common\.timezone " app/ tests/ --include="*.py"
grep -rn "from app\.common\.stock_code" app/ tests/ --include="*.py"
grep -rn "from app\.common\.stock_resolver" app/ tests/ --include="*.py"
grep -rn "from app\.common\.telegram " app/ tests/ --include="*.py"
grep -rn "from app\.common\.kis_factory" app/ tests/ --include="*.py"
grep -rn "import app\.api\." app/ tests/ --include="*.py"
```

모든 grep이 결과 없음(0건)이어야 한다. 남아있는 항목이 있으면 수동 수정.

- [ ] **Step 8: alembic/env.py import_models 경로 확인**

`backend/app/common/database.py`의 `import_models()` 함수에서 `import app.api.{domain}.model` → `import app.domains.{domain}.models`로 바뀌었는지 확인. Step 1~2에서 자동 치환되었을 것이나 재확인:

```bash
grep -n "import app\." /mnt/c/Soronprfbs/project/auto-stock/backend/app/common/database.py
```

예상 결과:
```
import app.domains.ai_log.models  # noqa: F401
import app.domains.disclosure.models  # noqa: F401
...
```

- [ ] **Step 9: 린트 + 테스트 실행**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
source .venv/bin/activate
ruff check app/ tests/ --fix
ruff format app/ tests/
pytest tests/ -v --timeout=30
```

린트 에러나 테스트 실패 시 수동 수정.

- [ ] **Step 10: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(backend): 전체 import 경로 업데이트 (domains, middlewares, common 하위구조)"
```

---

### Task 6: 테스트 디렉토리 미러 구조 정리

**Files:**
- Move: `tests/{domain}/` → `tests/domains/{domain}/`
- Move: `tests/engine/`, `tests/trading_engine/` → `tests/worker/trading/`
- Move: `tests/exit_rules/` → `tests/worker/trading/exit/`
- Move: `tests/swing/` → `tests/worker/trading/strategy/swing/` (비어있으면 삭제)
- Move: `tests/data_collector/` → `tests/worker/collector/`
- Move: `tests/kis_client/` → `tests/external/kis/`

- [ ] **Step 1: tests/domains/ 구조 생성 및 이동**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/tests
mkdir -p domains

# 도메인 테스트 이동
for domain in ai_log dashboard portfolio screener setting stock system trade; do
  [ -d "$domain" ] && git mv "$domain" "domains/$domain"
done
```

- [ ] **Step 2: tests/worker/ 구조 생성 및 이동**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/tests
mkdir -p worker/trading/exit worker/trading/strategy/swing worker/collector

# engine → worker/trading
[ -d "engine" ] && git mv engine/* worker/trading/ && rmdir engine
# trading_engine → worker/trading (병합)
[ -d "trading_engine" ] && cp -r trading_engine/* worker/trading/ && git rm -r trading_engine
# exit_rules → worker/trading/exit
[ -d "exit_rules" ] && git mv exit_rules/* worker/trading/exit/ && rmdir exit_rules
# swing → worker/trading/strategy/swing
[ -d "swing" ] && git mv swing/* worker/trading/strategy/swing/ && rmdir swing
# data_collector → worker/collector
[ -d "data_collector" ] && git mv data_collector/* worker/collector/ && rmdir data_collector
```

주의: 디렉토리 병합 시 __init__.py 충돌 가능. 충돌 시 하나만 유지.

- [ ] **Step 3: tests/external/ 구조 정리**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/tests
mkdir -p external/kis
# kis_client → external/kis
[ -d "kis_client" ] && git mv kis_client/* external/kis/ && rmdir kis_client
```

- [ ] **Step 4: __init__.py 누락 확인 및 추가**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend/tests
# 모든 디렉토리에 __init__.py 있는지 확인
find . -type d -exec sh -c 'test -f "$1/__init__.py" || touch "$1/__init__.py"' _ {} \;
```

- [ ] **Step 5: 테스트 파일 내부 import 경로 수정**

테스트 파일들은 Task 5에서 이미 `app.api` → `app.domains` 등으로 치환됨.
테스트 파일 간 상대 import가 있으면 수동 수정.

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
pytest tests/ -v --timeout=30
```

- [ ] **Step 6: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(backend): 테스트 디렉토리를 app/ 미러 구조로 정리"
```

---

### Task 7: 누락된 도메인 파일 뼈대 추가

**Files:**
- Create: `domains/dashboard/repositories.py`
- Create: `domains/disclosure/services.py`
- Create: `domains/scan_detail/services.py`, `repositories.py`
- Create: `domains/scan_log/services.py`, `repositories.py`
- Create: `domains/screener/schemas.py`
- Create: `domains/system/services.py`

- [ ] **Step 1: 각 도메인의 라우터를 읽고 서비스/리포지토리로 분리해야 할 로직 확인**

각 라우터 파일을 확인하여 직접 DB 접근이나 비즈니스 로직이 라우터에 있는지 파악한다:

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
# 라우터에서 get_db를 직접 사용하는 패턴 확인
grep -l "get_db" app/domains/*/routers.py
```

- [ ] **Step 2: 라우터에 비즈니스 로직이 인라인되어 있는 도메인 → service/repository 분리**

각 도메인별로 현재 라우터 코드를 읽고:
- DB 쿼리가 라우터에 직접 있으면 → `repositories.py`로 추출
- 비즈니스 로직이 라우터에 있으면 → `services.py`로 추출
- 라우터는 service만 호출하도록 리팩토링

**비어있는 뼈대만 필요한 도메인은 빈 파일 생성하지 않는다.** 실제 로직이 라우터에 있을 때만 분리한다. 로직이 없는 간단한 라우터(예: scan_log가 단순 조회만)는 굳이 service/repository를 만들지 않는다 — 컨벤션은 "필요한 파일만 생성"이므로.

- [ ] **Step 3: screener 도메인 정리**

`screener/services.py` (이전 `screener.py`)의 스키마 역할을 하는 타입이 있으면 `schemas.py`로 분리. `filters/` 서브패키지는 유지.

- [ ] **Step 4: 린트 + 테스트**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
source .venv/bin/activate
ruff check app/ tests/ --fix && ruff format app/ tests/
pytest tests/ -v --timeout=30
```

- [ ] **Step 5: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(backend): 누락된 도메인 service/repository 분리"
```

---

### Task 8: 의존성 방향 위반 수정 (worker → domains 제거)

**Files:**
- Modify: worker에서 `from app.domains.` import하는 18개 파일

- [ ] **Step 1: worker → domains 의존 목록 확인**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
grep -rn "from app\.domains\." app/worker/ --include="*.py"
```

대부분은 **모델 import** (예: `from app.domains.trade.models import Trade`)일 것이다.

- [ ] **Step 2: 의존 유형 분석 및 해결 전략 결정**

worker → domains 의존의 대부분은 SQLAlchemy 모델 import이다. 해결 옵션:

**옵션 A (권장):** 모델은 도메인의 핵심 정의이므로, worker가 domains의 **모델만** import하는 것은 허용한다. 컨벤션에 예외 규칙을 추가:

```
worker → domains의 models만 import 허용 (services, routers 등은 금지)
```

**옵션 B:** 모델을 common/models/로 이동 — 하지만 DDD 컨벤션 위반.

옵션 A를 채택. worker가 domains의 services/routers/repositories를 import하는 경우만 수정.

- [ ] **Step 3: services/routers/repositories import 확인 및 수정**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
grep -rn "from app\.domains\..*\.services import" app/worker/ --include="*.py"
grep -rn "from app\.domains\..*\.routers import" app/worker/ --include="*.py"
grep -rn "from app\.domains\..*\.repositories import" app/worker/ --include="*.py"
```

해당 import가 있으면 해당 로직을 common/ 또는 worker 내부로 이동한다.

- [ ] **Step 4: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(backend): worker→domains 의존성 방향 정리 (models만 허용)"
```

---

### Task 9: 컨벤션 문서 업데이트

**Files:**
- Modify: `.claude/rules/convention-backend.md`
- Modify: `docs/architecture.md`
- Modify: `backend/.claude/skills/convention-project-structure/SKILL.md`

- [ ] **Step 1: convention-backend.md에 모듈 의존성 규칙 추가**

핵심 요약 섹션에 추가:

```markdown
### 모듈 의존성
- domains/ → common, external 의존 가능
- worker/ → common, external 의존 가능. domains의 models만 import 허용
- external/ → common만 의존 가능
- common/ → 외부 의존 없음 (최하위)
```

- [ ] **Step 2: architecture.md 업데이트**

의존성 방향 다이어그램에 worker/external 규칙 추가. common/ 하위구조 반영:

```markdown
## common/ 구조
- middlewares/ — CORS, 에러 핸들러, 요청 ID
- exceptions/ — 커스텀 예외
- models/ — 공통 Base, Mixin
- logging/ — 비즈니스 로거 (AI 판단, 스캔)
- market/ — 장 시간, 거래일, 시간대
- stock/ — 종목코드, 종목 조회
- notification/ — 텔레그램 등 알림
- utils/ — 범용 유틸리티
```

- [ ] **Step 3: convention-project-structure SKILL.md 업데이트**

현재 디렉토리 레이아웃을 실제 구조에 맞게 수정.

- [ ] **Step 4: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "docs: 백엔드 컨벤션 문서에 모듈 의존성 규칙 및 common 하위구조 반영"
```

---

### Task 10: Phase 1 최종 검증 + 머지

- [ ] **Step 1: 전체 검증**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/backend
source .venv/bin/activate
ruff check app/ tests/ && ruff format --check app/ tests/
mypy app/ --ignore-missing-imports
pytest tests/ -v --timeout=30
```

- [ ] **Step 2: 빌드 확인 (Docker)**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
docker compose build api-server
```

- [ ] **Step 3: 머지**

```bash
git checkout main
git merge refactor/backend-convention
git branch -d refactor/backend-convention
```

---

## Phase 2: Frontend Refactoring

---

### Task 11: 브랜치 생성 + 빈 슬라이스/파일 정리

**Files:**
- Delete: `widgets/ai-decision-detail/`, `widgets/profit-chart/`, `widgets/real-time-ticker/`
- Delete: `features/setting/edit-ai-config/`, `features/setting/edit-trading-rule/`
- Delete: `pages/.tsx`

- [ ] **Step 1: 브랜치 생성**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git checkout -b refactor/frontend-convention
```

- [ ] **Step 2: 빈 슬라이스 삭제**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend/src

# 빈 widget 슬라이스
rm -rf widgets/ai-decision-detail
rm -rf widgets/profit-chart
rm -rf widgets/real-time-ticker

# 빈 feature 슬라이스
rm -rf features/setting/edit-ai-config
rm -rf features/setting/edit-trading-rule
# setting/ 하위에 다른 슬라이스가 없으면 setting/ 자체도 삭제
rmdir features/setting 2>/dev/null || true

# 빈 파일
rm -f pages/.tsx
```

- [ ] **Step 3: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(frontend): 빈 슬라이스 및 잔여 파일 정리"
```

---

### Task 12: entities 세그먼트 디렉토리화

**Files:**
- Move: `entities/*/api.ts` → `entities/*/api/api.ts`
- Move: `entities/*/model.ts` → `entities/*/model/types.ts`
- 모든 5개 entities 슬라이스 대상: stock, trade, portfolio, strategy, ai-decision

- [ ] **Step 1: stock 세그먼트 디렉토리화**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend/src/entities/stock
mkdir -p api model
git mv api.ts api/stockApi.ts
git mv model.ts model/types.ts
# ui/는 이미 디렉토리
```

- [ ] **Step 2: trade 세그먼트 디렉토리화**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend/src/entities/trade
mkdir -p api model
git mv api.ts api/tradeApi.ts
git mv model.ts model/types.ts
```

- [ ] **Step 3: portfolio 세그먼트 디렉토리화**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend/src/entities/portfolio
mkdir -p api model
git mv api.ts api/portfolioApi.ts
git mv model.ts model/types.ts
```

- [ ] **Step 4: strategy 세그먼트 디렉토리화**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend/src/entities/strategy
mkdir -p api model
git mv api.ts api/strategyApi.ts
git mv model.ts model/types.ts
```

- [ ] **Step 5: ai-decision 세그먼트 디렉토리화**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend/src/entities/ai-decision
mkdir -p api model
git mv api.ts api/aiDecisionApi.ts
git mv model.ts model/types.ts
```

- [ ] **Step 6: entities 내부 상대 import 수정**

각 entity의 api 파일에서 `../model` → `../model/types`로 수정:

예시 (stock/api/stockApi.ts):
```typescript
// 변경 전: import { WatchedStock } from "../model";
// 변경 후: import type { WatchedStock } from "../model/types";
```

각 entity의 ui 파일에서도 동일하게 상대 import 수정.

- [ ] **Step 7: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(frontend): entities 세그먼트 디렉토리화"
```

---

### Task 13: 모든 슬라이스에 index.ts 추가

**Files:**
- Create: 모든 entities, features, widgets 슬라이스에 `index.ts`

- [ ] **Step 1: entities index.ts 생성 (5개)**

`entities/stock/index.ts`:
```typescript
export { stockApi } from "./api/stockApi";
export type { WatchedStock, StockPrice, ChartPoint } from "./model/types";
export { default as StockPriceCard } from "./ui/StockPriceCard";
```

`entities/trade/index.ts`:
```typescript
export { tradeApi } from "./api/tradeApi";
export type { Trade, DailyPnl, StockStats, TradeStats } from "./model/types";
export { default as TradeStatusBadge } from "./ui/TradeStatusBadge";
```

`entities/portfolio/index.ts`:
```typescript
export { portfolioApi } from "./api/portfolioApi";
export type { Holding, Balance, Execution, BalanceItem, TodayTradesSummary, AccountBalance } from "./model/types";
export { default as HoldingRow } from "./ui/HoldingRow";
```

`entities/strategy/index.ts`:
```typescript
export { strategyApi } from "./api/strategyApi";
export type { StrategyConfig, ScanCandidate, ScanResult, EngineParams } from "./model/types";
```

`entities/ai-decision/index.ts`:
```typescript
export { aiDecisionApi } from "./api/aiDecisionApi";
export type { AiDecision } from "./model/types";
export { default as DecisionBadge } from "./ui/DecisionBadge";
```

**주의:** 실제 export 이름은 각 파일의 실제 export를 확인하여 정확히 맞춘다. 위 예시는 model.ts에서 발견된 타입을 기반으로 작성.

- [ ] **Step 2: features index.ts 생성 (6개)**

```typescript
// features/engine/start-engine/index.ts
export { default as StartEngineButton } from "./StartEngineButton";

// features/engine/stop-engine/index.ts
export { default as StopEngineButton } from "./StopEngineButton";

// features/stock/add-stock/index.ts
export { default as AddStockForm } from "./AddStockForm";

// features/stock/remove-stock/index.ts
export { default as RemoveStockButton } from "./RemoveStockButton";

// features/strategy/edit-strategy/index.ts
export { default as EditStrategyForm } from "./EditStrategyForm";

// features/strategy/toggle-strategy/index.ts
export { default as ToggleStrategyButton } from "./ToggleStrategyButton";
```

- [ ] **Step 3: widgets index.ts 생성 (11개 — 구현된 슬라이스만)**

```typescript
// widgets/sidebar/index.ts
export { Sidebar } from "./Sidebar";

// widgets/portfolio-summary/index.ts
export { default as PortfolioSummary } from "./PortfolioSummary";

// widgets/performance-summary/index.ts
export { default as PerformanceSummary } from "./PerformanceSummary";

// widgets/holdings-summary/index.ts
export { default as HoldingsSummary } from "./HoldingsSummary";

// widgets/engine-status/index.ts
export { default as EngineStatus } from "./EngineStatus";

// widgets/trade-table/index.ts
export { default as TradeTable } from "./TradeTable";

// widgets/price-header/index.ts
export { default as PriceHeader } from "./PriceHeader";

// widgets/price-chart/index.ts
export { default as PriceLineChart } from "./PriceLineChart";

// widgets/today-summary/index.ts
export { default as TodaySummary } from "./TodaySummary";

// widgets/screener-status/index.ts
export { default as ScreenerStatus } from "./ScreenerStatus";

// widgets/pipeline-timeline/index.ts
export { default as PipelineTimeline } from "./PipelineTimeline";
```

**주의:** 각 컴포넌트가 `export default`인지 named export인지 확인 필요. 위는 예시이며, 실제 export 방식에 맞춰야 한다.

- [ ] **Step 4: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(frontend): 모든 슬라이스에 index.ts (public API) 추가"
```

---

### Task 14: 전체 import 경로를 index.ts 경유로 변경

**Files:**
- Modify: 모든 pages, widgets, features에서 entities/features/widgets 직접 경로 import → index 경유

- [ ] **Step 1: entities import 변경**

모든 `.tsx`, `.ts` 파일에서:

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend

# 예: @/entities/stock/api → @/entities/stock
# 예: @/entities/stock/ui/StockPriceCard → @/entities/stock
# 예: @/entities/stock/model → @/entities/stock

# 이 작업은 자동화가 어렵다 — 각 import의 실제 심볼을 알아야 하기 때문.
# 파일별로 수동 수정하거나, 구현 에이전트가 파일을 읽고 변환한다.
```

**패턴:**
```typescript
// 변경 전
import { stockApi } from "@/entities/stock/api";
import StockPriceCard from "@/entities/stock/ui/StockPriceCard";
import type { WatchedStock } from "@/entities/stock/model";

// 변경 후
import { stockApi, StockPriceCard } from "@/entities/stock";
import type { WatchedStock } from "@/entities/stock";
```

모든 entities 슬라이스에 대해 동일하게 수행. 같은 슬라이스에서 여러 import가 있으면 하나로 합친다.

- [ ] **Step 2: features import 변경**

```typescript
// 변경 전
import AddStockForm from "@/features/stock/add-stock/AddStockForm";

// 변경 후
import { AddStockForm } from "@/features/stock/add-stock";
```

- [ ] **Step 3: widgets import 변경**

```typescript
// 변경 전
import { Sidebar } from "@/widgets/sidebar/Sidebar";

// 변경 후
import { Sidebar } from "@/widgets/sidebar";
```

- [ ] **Step 4: shared 내부 import는 유지**

shared 레이어는 세그먼트 단위 index.ts가 없으므로 (shared/ui/Button 등) 기존 직접 경로 유지.

- [ ] **Step 5: 타입체크 + 빌드 검증**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend
npx tsc -b
npm run build
```

에러 시 import 경로 수정.

- [ ] **Step 6: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(frontend): 모든 import를 index.ts (public API) 경유로 변경"
```

---

### Task 15: shared 정리 (훅 이동)

**Files:**
- Move: `shared/lib/useStrategyFilter.ts` → `shared/hooks/useStrategyFilter.ts`

- [ ] **Step 1: 훅 파일 이동**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend/src
git mv shared/lib/useStrategyFilter.ts shared/hooks/useStrategyFilter.ts
```

- [ ] **Step 2: import 경로 업데이트**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend
# 모든 파일에서 경로 치환
find src/ -name "*.ts" -o -name "*.tsx" | xargs sed -i 's|@/shared/lib/useStrategyFilter|@/shared/hooks/useStrategyFilter|g'
```

- [ ] **Step 3: 커밋**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git add -A && git commit -m "refactor(frontend): useStrategyFilter를 shared/hooks/로 이동"
```

---

### Task 16: Phase 2 최종 검증 + 머지

- [ ] **Step 1: 전체 검증**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock/frontend
npx tsc -b
npm run build
npm run lint
```

- [ ] **Step 2: 머지**

```bash
cd /mnt/c/Soronprfbs/project/auto-stock
git checkout main
git merge refactor/frontend-convention
git branch -d refactor/frontend-convention
```

---

## Self-Review Notes

- **Spec coverage:** 설계 스펙의 모든 항목(1-1~1-8, 2-1~2-5)이 Task로 매핑됨
- **Placeholder scan:** "TBD" 없음. Task 7(누락 도메인 파일)은 실제 코드를 읽어야 결정되므로 판단 기준만 명시
- **Type consistency:** import 치환 패턴이 일관됨 (`app.api.` → `app.domains.`, `.router` → `.routers`)
- **Risk:** Task 5(import 전체 업데이트)가 가장 위험 — sed 일괄 치환 후 반드시 수동 검증 + 린트 + 테스트
