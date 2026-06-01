# Auto-Stock

한국투자증권(KIS) Open API 기반 AI 자동매매 시스템. FastAPI + React + PostgreSQL + Redis + Docker.

## 참조 문서
- 백엔드 컨벤션: [.claude/rules/convention-backend.md](.claude/rules/convention-backend.md) (backend/ 작업 시 자동 주입)
- 프론트엔드 컨벤션: [.claude/rules/convention-frontend.md](.claude/rules/convention-frontend.md) (frontend/ 작업 시 자동 주입)
- 전략 튜닝 노트: [docs/strategy-tuning.md](docs/strategy-tuning.md) — 전략별 실거래 승률·수익률·유의미 지표 기록. 전략 게이트/파라미터 수정 시 이 문서를 근거로 판단하고, 거래 데이터가 쌓이면 갱신한다.

## 개발 커맨드

### Backend
```bash
cd backend && source .venv/bin/activate
uv sync                                       # 의존성 설치/동기화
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
- `backend/app/domains/{name}/` — 도메인별 routers/schemas/services/repositories/models (복수형)
  - 도메인: ai_log, dashboard, disclosure, portfolio, scan_detail, scan_log, screener, setting, stock, system, trade
- `backend/app/worker/trading/` — 매매 엔진 (`strategy/{scalping,daytrading,swing,closing_price,pullback}` + core/executor/exit/jobs/ai_advisor)
  - `breakout`은 별도 폴더 아님 — `engine_factory.py`에서 `closing_price` 엔진의 별칭으로 매핑
- `backend/app/worker/collector/` — 실시간 시세 수집 (WebSocket → Redis Streams)
- `backend/app/worker/backtest/` — 전략 백테스트 워커
- `backend/app/external/kis/` — 한투 API 클라이언트 (REST + WebSocket)
- `backend/app/external/dart/` — DART 공시 수집
- `backend/tests/` — `backend/app/` 미러 구조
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
- Write/Edit 시 `.claude/hooks/{pre,post}_write.py` 자동 실행 (포매팅/검증) — 실패 시 hook 메시지 확인
