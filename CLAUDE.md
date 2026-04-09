# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

한국투자증권(KIS) Open API 기반 AI 자동매매 시스템. FastAPI + React + PostgreSQL + Redis + Docker.

## Development Commands

### Backend

```bash
# 가상환경 활성화
cd backend && source .venv/bin/activate

# 테스트 실행
pytest tests/ -v

# 특정 도메인 테스트
pytest tests/trade/ -v
pytest tests/kis_client/ -v

# 커버리지
pytest --cov=app tests/

# Alembic 마이그레이션
alembic upgrade head
alembic revision --autogenerate -m "description"

# 린트
ruff check app/ tests/
ruff format app/ tests/

# 타입체크
mypy app/
```

### Frontend

```bash
cd frontend

# 개발 서버
npm run dev

# 테스트
npm test
npm run test:coverage

# 린트
npm run lint

# 타입체크 (Docker 빌드와 동일하게 tsc -b 선행 필수)
npx tsc -b

# 빌드
npm run build
```

### Docker

```bash
# 전체 실행
docker compose up -d

# 인프라만
docker compose up -d postgres redis

# 특정 서비스
docker compose up api-server

# 로그
docker compose logs -f trading-engine

# 전체 중지
docker compose down
```

## Architecture

- **backend/app/api/{domain}/**: 도메인별 router/schema/service/repository/model
- **backend/app/worker/trading/**: 매매 엔진 (멀티 전략: scalping, daytrading, swing, closing_price, pullback, breakout)
- **backend/app/worker/collector/**: 실시간 시세 수집 (WebSocket → Redis Streams → PostgreSQL)
- **backend/app/external/kis/**: 한투 API 클라이언트 (REST + WebSocket)
- **backend/app/external/dart/**: DART 공시 수집
- **backend/app/bootstrap.py**: 로깅 KST 설정 (모든 워커의 첫 import)
- **frontend/src/**: React FSD 구조 (app/pages/widgets/features/entities/shared)

## Conventions (MUST FOLLOW)

### Python (Backend)
- 파일명: `snake_case.py`
- 클래스: `PascalCase` (예: `TradeService`, `TradeCreateRequest`)
- 함수/변수: `snake_case` (예: `get_trade_list()`, `stock_code`)
- 상수: `UPPER_SNAKE_CASE` (예: `MAX_RETRY_COUNT`)
- Boolean: `is_` / `has_` / `can_` 접두사 (예: `is_active`)
- Enum: `PascalCase` 클래스 + `UPPER_SNAKE_CASE` 멤버
- 예외: `PascalCase` + `Error` 접미사 (예: `TradeNotFoundError`)
- 비공개: `_` 접두사 (예: `_validate_order()`)

### 도메인 패키지 구조 (Python)
```
{domain}/
├── __init__.py
├── router.py        # 엔드포인트 정의
├── schema.py        # Pydantic 요청/응답 스키마
├── service.py       # 비즈니스 로직
├── repository.py    # DB 접근 (SQLAlchemy 쿼리)
└── model.py         # SQLAlchemy 모델
```

### API Design
- URL: kebab-case, 리소스 복수형 (예: `/api/trades`, `/api/ai-logs`)
- JSON 필드: camelCase (예: `stockCode`, `totalAmount`)
- 쿼리 파라미터: camelCase (예: `?perPage=20&stockCode=005930`)
- 에러 코드: UPPER_SNAKE_CASE, 도메인 접두사 (예: `TRADE_NOT_FOUND`)
- CamelModel Base 사용: Pydantic alias_generator로 snake→camel 자동 변환
- 단건 응답: 객체 직접 반환 (envelope 없음)
- 목록 응답: `{ "items": [...] }` (ListResponse)
- 페이징 목록: `{ "items": [...], "pagination": {...} }` (PaginatedResponse)
- 에러 응답: `{ "error": { "code": "...", "message": "...", "details": null } }`
- 삭제: 204 No Content

### Database
- 테이블명: 단수형, snake_case (예: `trade`, `watched_stock`)
- PK: `id` (UUID, gen_random_uuid())
- FK: `{entity}_id` (예: `ai_decision_id`)
- Boolean: `is_` 접두사 (예: `is_active`)
- 시간: `TIMESTAMPTZ` (UTC), `_at` 접미사 (예: `created_at`)
- 상태값: 소문자 snake_case (예: `active`, `pending`)
- 제약조건: `pk_`, `fk_`, `uq_`, `idx_` 접두사
- 모든 테이블/컬럼에 `COMMENT ON` 작성

### React (Frontend)
- FSD 아키텍처: app -> pages -> widgets -> features -> entities -> shared
- 상위 레이어는 하위 레이어만 import 가능 (역방향 금지)
- 컴포넌트 파일: `PascalCase.tsx` (예: `TradeTable.tsx`)
- 훅 파일: `camelCase.ts` (예: `useWebSocket.ts`)
- 유틸 파일: `kebab-case.ts` (예: `format-date.ts`)
- 디렉토리: `kebab-case` (예: `trade-history/`)
- 타입명: PascalCase, `I` 접두사 없음 (예: `Trade`, `AiDecision`)
- Props: `PascalCase` + `Props` 접미사 (예: `TradeTableProps`)
- 이벤트 핸들러: `handle` + 이벤트명 (예: `handleSubmit`)
- 콜백 props: `on` + 이벤트명 (예: `onSelect`)
- 상수: `UPPER_SNAKE_CASE`

### DateTime
- DB/API/서버: UTC (TIMESTAMPTZ, ISO 8601 `Z` 접미사)
- 프론트엔드: dayjs로 UTC->KST 변환하여 표시
- Python: `datetime.now(timezone.utc)` 사용 (naive datetime 금지)

### Logging
- structlog + KstPrefixRenderer로 `[YYYY-MM-DD HH:MM:SS][level] message key=value` 형식 출력
- 모든 워커는 `import app.bootstrap`으로 KST 타임스탬프 적용
- 워커별 `strategy=` 필드 필수: collector, ws_client, scalping, daytrading, swing 등
- 민감정보 (토큰, 비밀번호) 로깅 절대 금지

### Git
- Conventional Commits: `{type}({scope}): {subject}`
- 브랜치: `feat/`, `fix/`, `refactor/`, `chore/` + kebab-case
- 한글 커밋 메시지 허용

## Key Decisions
- KIS 실전/모의 전환: `KIS_IS_REAL` 환경변수로 도메인+tr_id 자동 매핑
- AI Provider: `AI_PROVIDER` 환경변수로 claude/openai/gemini 선택
- Redis Streams 사용 (Pub/Sub 아님 - 메시지 유실 방지)
- Alembic 마이그레이션은 api-server 컨테이너 시작 시 자동 실행
- 배포: GitLab CI → main 브랜치 push 시 Oracle 서버에 자동 배포 (docker compose)
- Python 패키지 관리: uv (pyproject.toml + uv.lock)

## Reference Documents
- 설계 문서: `/mnt/c/Soronprfbs/obsidian/1.Project/Auto-Stock/00-설계문서.md`
- 구현 계획: `/mnt/c/Soronprfbs/obsidian/1.Project/Auto-Stock/01-구현계획.md`
