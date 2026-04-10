# Auto-Stock

한국투자증권(KIS) Open API 기반 AI 자동매매 시스템. FastAPI + React + PostgreSQL + Redis + Docker.

## 참조 문서
- 아키텍처: [docs/architecture.md](docs/architecture.md)
- 백엔드 컨벤션: [.claude/rules/convention-backend.md](.claude/rules/convention-backend.md) (backend/ 작업 시 자동 주입)
- 프론트엔드 컨벤션: [.claude/rules/convention-frontend.md](.claude/rules/convention-frontend.md) (frontend/ 작업 시 자동 주입)

## 개발 커맨드

### Backend
```bash
cd backend && source .venv/bin/activate
pytest tests/ -v                              # 테스트
pytest --cov=app tests/                       # 커버리지
alembic upgrade head                          # 마이그레이션 적용
alembic revision --autogenerate -m "desc"     # 마이그레이션 생성
ruff check app/ tests/ && ruff format app/ tests/  # 린트
mypy app/                                     # 타입체크
```

### Frontend
```bash
cd frontend
npm run dev                                   # 개발 서버
npm test                                      # 테스트
npx tsc -b                                    # 타입체크 (Docker 빌드와 동일, 필수)
npm run build                                 # 빌드
npm run lint                                  # 린트
```

### Docker
```bash
docker compose up -d                          # 전체 실행
docker compose up -d postgres redis           # 인프라만
docker compose logs -f trading-engine         # 로그
docker compose down                           # 중지
```

## 아키텍처 경로
- `backend/app/api/{domain}/` — 도메인별 router/schema/service/repository/model
- `backend/app/worker/trading/` — 매매 엔진 (scalping, daytrading, swing, closing_price, pullback, breakout)
- `backend/app/worker/collector/` — 실시간 시세 수집 (WebSocket → Redis Streams)
- `backend/app/external/kis/` — 한투 API 클라이언트 (REST + WebSocket)
- `backend/app/external/dart/` — DART 공시 수집
- `frontend/src/` — React FSD 구조 (app/pages/widgets/features/entities/shared)

## 공통 컨벤션 (skills 미포함 영역)

### DateTime
- DB/API/서버: UTC (`TIMESTAMPTZ`, ISO 8601 `Z`)
- 프론트엔드: dayjs로 UTC→KST 변환 표시
- Python: `datetime.now(timezone.utc)` (naive datetime 금지)

### Logging
- structlog + KstPrefixRenderer: `[YYYY-MM-DD HH:MM:SS][level] message key=value`
- 모든 워커: `import app.bootstrap` (KST 타임스탬프)
- 워커별 `strategy=` 필드 필수
- 민감정보 로깅 금지

## Key Decisions
- KIS 실전/모의 전환: `KIS_IS_REAL` 환경변수
- AI Provider: `AI_PROVIDER` 환경변수 (claude/openai/gemini)
- Redis Streams (Pub/Sub 아님 — 메시지 유실 방지)
- Alembic 마이그레이션: api-server 시작 시 자동 실행
- 배포: GitLab CI → main push → Oracle 서버 docker compose
- Python 패키지: uv (pyproject.toml + uv.lock)
