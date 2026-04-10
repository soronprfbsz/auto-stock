# Monolith Architecture

## 기술 스택

### Backend (backend/)
- FastAPI + SQLAlchemy + Alembic + PostgreSQL

### Frontend (frontend/)
- React + TypeScript + Zustand + TailwindCSS

## 프로젝트 구조

```
project/
├── backend/
│   └── app/
│       ├── domains/              # 도메인별 비즈니스 로직
│       │   └── {domain}/
│       │       ├── routers.py
│       │       ├── services.py
│       │       ├── repositories.py
│       │       ├── schemas.py
│       │       └── models.py
│       ├── common/               # 공통 인프라
│       │   ├── config.py
│       │   ├── database.py
│       │   ├── dependency.py
│       │   ├── schema.py
│       │   ├── seeds.py
│       │   ├── middlewares/      # CORS, 에러 핸들러, 요청 ID
│       │   ├── exceptions/       # 커스텀 예외
│       │   ├── logging/          # 비즈니스 로거 (AI 판단, 스캔)
│       │   ├── market/           # 장 시간, 거래일, 시간대
│       │   ├── stock/            # 종목코드, 종목 조회
│       │   ├── notification/     # 텔레그램 등 알림
│       │   ├── models/           # 공통 Base, Mixin
│       │   └── utils/            # 범용 유틸리티
│       ├── external/             # 외부 API 클라이언트
│       │   ├── kis/              # 한투 API (REST + WebSocket)
│       │   └── dart/             # DART 공시 수집
│       ├── worker/               # 백그라운드 워커
│       │   ├── trading/          # 매매 엔진 (전략, 실행, 매도)
│       │   └── collector/        # 실시간 시세 수집
│       ├── main.py
│       └── tests/                # app/ 미러 구조
└── frontend/
    └── src/
        ├── app/
        ├── pages/
        ├── widgets/
        ├── features/
        ├── entities/
        ├── shared/
        └── tests/
```

## 백엔드 의존성 규칙

### 도메인 내부
- routers → services → repositories (단방향)
- 도메인 간: service → service만 허용

### 최상위 모듈 간
- domains/ → common, external 의존 가능
- worker/ → common, external 의존 가능
- worker/ → domains: models 항상 허용, setting/screener는 명시적 예외
- worker/ → domains: routers, schemas import 금지
- external/ → common만 의존 가능
- common/ → 외부 의존 없음 (최하위)

## 프론트엔드 레이어 규칙
- import 방향: app → pages → widgets → features → entities → shared
- 역방향 금지, 같은 레이어 슬라이스 간 직접 import 금지
- 각 슬라이스는 index.ts를 통해 public API만 노출
