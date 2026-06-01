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

실거래(real) 데이터 + 실제 과거 가격으로 전략별 수익을 개선하는 절차. 스킬 파이프라인: **①`strategy-tuning-analysis`(진단+cf 확인) → ②사용자가 문서 확인 → ③`strategy-tuning-run`(적용)**.
**mock은 유령체결·정산지연으로 부정확 → 튜닝에 쓰지 않는다(모든 도구가 real 기본).**

**진단 → 확인 → 튜닝**을 전략군별 카운터팩추얼 도구로 수행한다(전략군별로 분리):

| 전략군 | 진단(공통) | 정밀 확인(반사실 도구) | 주 튜닝 레버 |
|---|---|---|---|
| **스캘핑** `scalping_vwap` | `analyze_strategy_pnl.py` [GE]·[6]·[R] | `counterfactual_scalping_vwap.py` — scan_detail 신호를 `price_history` tick에 재생(SL −2%/트레일링/300s) | `tick_screening.*`(range_position·vwap_day_gap)·`tick_exit.*` |
| **데이트레이딩** `daytrading` | 〃 [3]·[5]·[GE]·[R] | `counterfactual_daytrading.py` — 실제 라운드트립의 장중 청산정책(트레일링·시간익절) 비교 | `exit_rules.*`(time_profit_lock·trailing)·`entry_filters.*` |
| **나머지·일봉** `pullback`/`closing_price`/`breakout` | 〃 | `counterfactual_daily.py` — KOSPI 유니버스 일봉 재스캔(라이브 config 로드) | `scanner.*` 임계값·`exit_rules.*`(SL/TP)·사이징 |

(신규 전략 후보 발굴은 `shadow_*.py` → `docs/strategy-research.md`. 과거 가격은 daytrading/scalping=`price_history` tick, 일봉=KIS API.)

1. **진단** — "전략 분석" 요청 → 스킬이 `analyze_strategy_pnl.py`(real-only)로 손익·청산사유·시간대·재진입·[GE] 게이트 효용성·지표 상관을 뽑고 `docs/strategy-tuning.md`를 갱신. 상단 **게이트 조치 큐**가 게이트를 ①헛수고-제거 / ②유지·강화 / ③도입 / ④수정으로 1차 분류.

2. **확인** — 조치 후보를 전략군별 `counterfactual_*.py`로 청산룰까지 재생해 확정. [GE]의 단순 forward+는 1차 스크리닝일 뿐 — **실제 청산룰을 통과해 실현되는지** 검증한다(daytrading은 vwap_exit 승률이 낮아 forward+가 실현 안 되는 경우 많음). **매매 파라미터를 바꾸기 전 반드시 거친다.**

3. **튜닝** — "튜닝 적용해줘"(`/strategy-tuning-run`) 요청 → 스킬이 조치 큐의 **cf 검증된 제안만** 골라 제안→승인→적용(반자동). config 키는 DB UPDATE로 즉시(CI/CD 재시작 자동), 코드 상수는 워크트리 커밋+별도 push 확인(seed 기본값이 있으면 `seeds.py`도 함께). 적용 후 `docs/strategy-tuning.md` **변경 이력**에 한 줄 + 조치 큐 상태 전이(`제안`→`적용됨-검증대기`→(다음 분석)`완료`). forward 표본(≈50건) 축적 후 효과 재평가.

> **① 진단(`strategy-tuning-analysis`+analyze+cf) → ② 사용자 문서 확인 → ③ 튜닝(`strategy-tuning-run`, 검증된 것만 적용·기록).** real 데이터만, "데이터가 말하게 하라" — 표본·방향성이 충분할 때만 바꾼다.
