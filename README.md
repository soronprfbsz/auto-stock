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

## 전략 튜닝 실행 방법

실거래 데이터로 진입 게이트·파라미터를 튜닝하는 권장 절차. (스킬: `strategy-tuning-analysis`)

1. **분석 — "전략 분석" 또는 "strategy-tuning 갱신" 요청** → `strategy-tuning-analysis` 스킬이 운영 컨테이너에서 `analyze_strategy_pnl.py --indicators`를 돌려 손익·청산·재진입·게이트 분포·**[GE] 게이트 효용성**·지표 상관을 뽑고, `docs/strategy-tuning.md`를 최신 스냅샷으로 갱신한다. 문서 상단 **게이트 조치 큐**가 게이트를 ①헛수고-제거 / ②유의미-유지·강화 / ③도입 / ④수정으로 1차 분류해 준다.

2. **정밀 검증 — 조치 큐의 후보를 `counterfactual_scalping.py`(cf.py)로 확인** → [GE]의 단순 forward 수익률은 1차 스크리닝일 뿐이다. ①헛수고(과차단) 완화 후보나 임계값 튜닝 후보는 **cf.py로 청산룰(TP/SL/be_plus/timeout) 시뮬 P&L까지 재생해 확정**한다(막은 틱/바꾼 임계값이 실제로 +였는지). 예: `second_pullback`은 [GE]에서 +0.13%였고 cf.py 청산룰 시뮬에서도 +0.17%/건·52%승(n=63)으로 확인돼 완화함. 단순 forward와 청산룰 P&L이 갈리는 경우가 있으므로 **매매 파라미터를 바꾸기 전엔 cf.py 검증을 거친다.**

3. **개선 적용 — 검증된 조치만 실행** → config 키는 DB에서 즉시(예: `tick_screening.*`, `max_daily_entries_per_stock`), 코드 상수는 배포 필요(예: `IMBALANCE_RATIO_THRESHOLD`). seed값이 있는 경우 seeds.py도 수정. 적용 후 `docs/strategy-tuning.md`의 해당 전략 **변경 이력**에 한 줄 남기고, 다음 분석에서 효과를 확인한다(조치 큐 상태를 `배포됨-검증대기`→`완료`로 전이).

> 요약: **① 스킬로 분석·문서화 → ② cf.py로 정밀 검증 → ③ 검증된 것만 적용·기록.** "데이터가 말하게 하라" — 표본·방향성이 충분할 때만 바꾼다.
