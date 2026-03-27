# AGENTS.md

## Subagent Definitions

### backend-agent
- **역할**: 백엔드 Python 코드 구현 (FastAPI, SQLAlchemy, 비즈니스 로직)
- **작업 범위**: `backend/` 디렉토리 내 모든 파일
- **컨벤션**: CLAUDE.md의 Python/API/Database 컨벤션 준수
- **테스트**: 구현 후 반드시 `pytest` 실행하여 통과 확인
- **참고**: 설계문서 섹션 5 (API Server), 섹션 6 (DB 스키마)

### frontend-agent
- **역할**: React 프론트엔드 구현 (TypeScript, FSD 구조)
- **작업 범위**: `frontend/` 디렉토리 내 모든 파일
- **컨벤션**: CLAUDE.md의 React/TypeScript 컨벤션 준수
- **FSD 규칙**: 상위 레이어(pages)는 하위 레이어(entities)만 import 가능
- **테스트**: 구현 후 `npm test` 실행하여 통과 확인

### kis-client-agent
- **역할**: 한국투자증권 API 클라이언트 모듈 구현
- **작업 범위**: `backend/app/kis_client/` 디렉토리
- **참고**: 설계문서 섹션 3 (한투 API 스펙), 섹션 4.1 (KIS Client 설계)
- **주의사항**:
  - 토큰 캐싱 (Redis + 파일 이중 백업)
  - Rate Limiting (초당 20건 Semaphore)
  - hashkey 주문성 API 자동 첨부
  - 실전/모의 tr_id 자동 매핑

### trading-engine-agent
- **역할**: 기술지표, AI Advisor, 주문 실행, 엔진 루프 구현
- **작업 범위**: `backend/app/trading_engine/` 디렉토리
- **참고**: 설계문서 섹션 4.3~4.4 (Trading Engine, AI Advisor 설계)
- **주의사항**:
  - 리스크 관리 규칙 전체 구현 (일일/주간/월간 손실률, 연속 손실 등)
  - AI fallback (장애 시 hold 반환)
  - LLM Structured Output 강제
  - 엔진 재시작 시 미결 포지션 복구

### infra-agent
- **역할**: Docker, Nginx, CI/CD, Alembic 설정
- **작업 범위**: `docker-compose.yml`, `nginx/`, `Dockerfile`들, `alembic/`
- **참고**: 설계문서 섹션 8 (Docker 구성)
