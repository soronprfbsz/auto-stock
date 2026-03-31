# Auto Stock - AI 자동매매 시스템

한국투자증권(KIS) Open API 기반 AI 자동매매 시스템.
DART 공시를 AI가 분석하여 스윙 매매하거나, 기술적 지표 기반 스캘핑 매매를 자동 수행합니다.

## 기술 스택

- **Backend**: FastAPI, SQLAlchemy, Alembic, structlog
- **Frontend**: React, TypeScript, Vite, TailwindCSS, Recharts
- **Infra**: PostgreSQL, Redis, Docker Compose
- **AI**: Claude / OpenAI / Gemini (전환 가능)
- **외부 API**: 한국투자증권 KIS, DART 공시, Telegram

## 프로젝트 구조

```
stock-automation/
├── backend/
│   └── app/
│       ├── api/                 # REST API (도메인별 router/schema/service/repository/model)
│       │   ├── portfolio/       #   보유 종목
│       │   ├── trade/           #   매매 이력
│       │   ├── stock/           #   감시 종목
│       │   ├── ai_log/          #   AI 판단 로그
│       │   ├── disclosure/      #   공시 분석
│       │   ├── setting/         #   전략/리스크 설정
│       │   └── ...
│       ├── external/            # 외부 API 연동
│       │   ├── kis/             #   한투 API 클라이언트
│       │   └── dart/            #   DART 공시 수집/파서
│       ├── worker/              # 백그라운드 프로세스
│       │   ├── swing/           #   스윙 매매 엔진 (공시 기반)
│       │   ├── engine/          #   스캘핑 매매 엔진 (지표 기반)
│       │   └── collector/       #   실시간 시세 수집
│       └── common/              # 공통 (DB, 스키마, 텔레그램 등)
├── frontend/
│   └── src/                     # React FSD 아키텍처
│       ├── pages/               #   페이지 (대시보드, 매매이력, 종목상세 등)
│       ├── widgets/             #   위젯 (차트, 요약 카드 등)
│       ├── features/            #   기능 모듈
│       ├── entities/            #   도메인 모델/API
│       └── shared/              #   공통 UI/유틸
└── docker-compose.yml
```

## 서비스 구조

```
┌─────────────┐     ┌──────────────┐
│  Frontend   │────>│  API Server  │──── PostgreSQL
│  (React)    │     │  (FastAPI)   │──── Redis
│  :5173/8081 │     │    :8000     │
└─────────────┘     └──────┬───────┘
                           │
              ┌────────────┼────────────┐
              │            │            │
     ┌────────▼──┐  ┌──────▼─────┐  ┌──▼───────────┐
     │  Trading  │  │   Data     │  │   Telegram    │
     │  Engine   │  │ Collector  │  │  Notification │
     └───────────┘  └────────────┘  └───────────────┘
              │            │
        ┌─────▼─────┐  ┌──▼──┐
        │  KIS API  │  │DART │
        │ (매매/시세)│  │(공시)│
        └───────────┘  └─────┘
```

| 서비스 | 역할 |
|--------|------|
| **api-server** | REST API, DB 마이그레이션 (시작 시 자동) |
| **trading-engine** | 활성 전략에 따라 스윙/스캘핑 엔진 실행 |
| **data-collector** | 실시간 시세 수집 (스캘핑 전략 시) |
| **frontend** | 대시보드, 종목 관리, 매매 이력, 전략 설정 |

## 로컬 실행

### 사전 준비

1. `.env.example`을 복사하여 `.env` 작성
2. KIS API 키, AI API 키, DART API 키 등 필수값 입력

```bash
cp .env.example .env
# .env 파일 편집
```

### 실행

```bash
# 1. 백엔드 (Docker)
docker compose up -d

# 2. 프론트엔드 (로컬 개발 서버)
cd frontend
npm install
npm run dev
# → http://localhost:5173
```

### 개발 시 자주 쓰는 명령

```bash
# 백엔드만 재빌드
docker compose up -d --build api-server trading-engine

# 로그 확인
docker compose logs -f trading-engine

# 전체 중지
docker compose down
```
