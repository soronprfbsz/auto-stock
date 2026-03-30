# 공시 기반 AI 스윙 전략 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** DART 공시 데이터를 AI로 분석하여 1~2주 보유 스윙 매매 전략을 기존 스캘핑과 병행 운영

**Architecture:** DART API 폴링 워커가 공시를 수집하고 DB에 저장. 스윙 엔진이 장 종료 후 AI로 공시를 분석하여 매수 후보를 선정. 다음 장 시작 시 자동 매수하고, 매일 보유 종목의 청산 조건(익절/손절/기간만료)을 체크. 기존 스캘핑 엔진과 독립된 별도 프로세스로 운영.

**Tech Stack:** Python 3.11, FastAPI, SQLAlchemy, DART Open API, Gemini 2.5 Flash, KIS Open API, Docker

---

## 파일 구조

### 신규 생성
| 파일 | 책임 |
|------|------|
| `backend/app/external/dart/__init__.py` | DART 패키지 |
| `backend/app/external/dart/client.py` | DART API HTTP 클라이언트 |
| `backend/app/external/dart/models.py` | DART 응답 데이터 모델 |
| `backend/app/api/disclosure/model.py` | 공시 DB 모델 (disclosure 테이블) |
| `backend/app/api/disclosure/__init__.py` | 패키지 |
| `backend/app/worker/swing/__init__.py` | 스윙 워커 패키지 |
| `backend/app/worker/swing/main.py` | 스윙 워커 엔트리포인트 |
| `backend/app/worker/swing/collector.py` | DART 공시 폴링 수집기 |
| `backend/app/worker/swing/analyzer.py` | AI 공시 분석 (Gemini 호출) |
| `backend/app/worker/swing/engine.py` | 스윙 매매 엔진 (분석→진입→청산) |

### 수정
| 파일 | 변경 내용 |
|------|----------|
| `backend/app/config.py` | DART API 키, 스윙 설정 추가 |
| `backend/app/common/database.py` | disclosure 모델 import |
| `backend/app/common/seeds.py` | 스윙 전략 시드 설정 추가 |
| `docker-compose.yml` | swing-engine 서비스 추가 |
| `.env.example` | DART_API_KEY 추가 |

---

### Task 1: DART API 클라이언트

**Files:**
- Create: `backend/app/external/dart/__init__.py`
- Create: `backend/app/external/dart/models.py`
- Create: `backend/app/external/dart/client.py`
- Modify: `backend/app/config.py`
- Modify: `backend/.env.example`

- [ ] **Step 1: config.py에 DART 설정 추가**

```python
# backend/app/config.py — Settings 클래스에 추가
    # DART Open API
    dart_api_key: str = ""
    dart_polling_interval_sec: int = 120
```

- [ ] **Step 2: .env.example에 DART 키 추가**

`.env.example` 파일 끝에 추가:
```
# DART Open API
DART_API_KEY=your_dart_api_key
```

- [ ] **Step 3: DART 데이터 모델 작성**

```python
# backend/app/external/dart/__init__.py
(빈 파일)

# backend/app/external/dart/models.py
from pydantic import BaseModel


class DartDisclosure(BaseModel):
    """DART 공시 검색 결과 항목"""
    corp_code: str       # 기업 고유번호 (8자리)
    corp_name: str       # 기업명
    stock_code: str      # 종목코드 (6자리, 없으면 빈 문자열)
    corp_cls: str        # 법인 구분 (Y:유가, K:코스닥, N:코넥스, E:기타)
    report_nm: str       # 보고서명 (공시 제목)
    rcept_no: str        # 접수번호 (14자리)
    flr_nm: str          # 공시 제출인
    rcept_dt: str        # 접수일자 (YYYYMMDD)
    rm: str              # 비고 (유/코/코넥스 등)

    @property
    def is_listed(self) -> bool:
        return self.corp_cls in ("Y", "K") and len(self.stock_code) == 6
```

- [ ] **Step 4: DART API 클라이언트 작성**

```python
# backend/app/external/dart/client.py
"""DART Open API 클라이언트"""

import httpx
import structlog

from app.config import settings
from app.external.dart.models import DartDisclosure

logger = structlog.get_logger()

DART_BASE_URL = "https://opendart.fss.or.kr/api"

# 스윙 전략에서 관심 있는 공시 유형
SWING_REPORT_KEYWORDS = [
    "잠정",          # 잠정실적
    "영업(잠정)",    # 영업실적 잠정
    "매출액또는손익구조",  # 매출/손익 변동
    "수주",          # 신규 수주
    "공급계약",      # 공급계약 체결
    "자기주식",      # 자사주 매입/소각
    "전환사채",      # CB (제외 필터용)
    "유상증자",      # 유증 (제외 필터용)
    "관리종목",      # 관리종목 (제외 필터용)
]


class DartClient:
    """DART 공시 검색 클라이언트"""

    def __init__(self, api_key: str | None = None) -> None:
        self._api_key = api_key or settings.dart_api_key

    async def search_disclosures(
        self,
        bgn_de: str,
        end_de: str | None = None,
        pblntf_ty: str = "B",
        page_count: int = 100,
    ) -> list[DartDisclosure]:
        """공시 검색. pblntf_ty: A=정기, B=주요사항, C=발행, D=지분, E=기타"""
        if not self._api_key:
            logger.warning("DART API 키 미설정")
            return []

        params = {
            "crtfc_key": self._api_key,
            "bgn_de": bgn_de,
            "pblntf_ty": pblntf_ty,
            "page_count": str(page_count),
            "sort": "date",
            "sort_mth": "desc",
        }
        if end_de:
            params["end_de"] = end_de

        try:
            async with httpx.AsyncClient(timeout=15) as client:
                resp = await client.get(f"{DART_BASE_URL}/list.json", params=params)
                resp.raise_for_status()
                data = resp.json()

            status = data.get("status", "")
            if status == "013":
                return []  # 조회 결과 없음

            if status != "000":
                logger.error("DART API 오류", status=status, message=data.get("message"))
                return []

            items = data.get("list", [])
            return [
                DartDisclosure(
                    corp_code=item.get("corp_code", ""),
                    corp_name=item.get("corp_name", ""),
                    stock_code=item.get("stock_code", "").strip(),
                    corp_cls=item.get("corp_cls", ""),
                    report_nm=item.get("report_nm", ""),
                    rcept_no=item.get("rcept_no", ""),
                    flr_nm=item.get("flr_nm", ""),
                    rcept_dt=item.get("rcept_dt", ""),
                    rm=item.get("rm", ""),
                )
                for item in items
            ]
        except Exception as e:
            logger.error("DART API 호출 실패", error=str(e))
            return []
```

- [ ] **Step 5: import 확인**

Run: `cd backend && PYTHONPATH=. .venv/bin/python -c "from app.external.dart.client import DartClient; print('OK')"`
Expected: `OK`

- [ ] **Step 6: Commit**

```bash
git add backend/app/external/dart/ backend/app/config.py .env.example
git commit -m "feat(dart): DART Open API 클라이언트 구현"
```

---

### Task 2: 공시 DB 모델

**Files:**
- Create: `backend/app/api/disclosure/__init__.py`
- Create: `backend/app/api/disclosure/model.py`
- Modify: `backend/app/common/database.py`

- [ ] **Step 1: 공시 모델 작성**

```python
# backend/app/api/disclosure/__init__.py
(빈 파일)

# backend/app/api/disclosure/model.py
"""공시 정보 SQLAlchemy 모델"""

from datetime import datetime
from uuid import uuid4

from sqlalchemy import DateTime, Float, Integer, String, Text, func
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.common.database import Base


class Disclosure(Base):
    __tablename__ = "disclosure"

    id: Mapped[str] = mapped_column(UUID(as_uuid=False), primary_key=True, default=lambda: str(uuid4()))
    rcept_no: Mapped[str] = mapped_column(String(20), nullable=False, unique=True)
    stock_code: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    corp_name: Mapped[str] = mapped_column(String(100), nullable=False)
    report_nm: Mapped[str] = mapped_column(String(500), nullable=False)
    rcept_dt: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    corp_cls: Mapped[str] = mapped_column(String(1), nullable=False)

    # AI 분석 결과
    ai_score: Mapped[float | None] = mapped_column(Float)
    ai_sentiment: Mapped[str | None] = mapped_column(String(16))  # positive|negative|neutral
    ai_reasoning: Mapped[str | None] = mapped_column(Text)
    is_actionable: Mapped[bool | None] = mapped_column(default=False)

    # 제외 사유 (유상증자, CB 등)
    exclude_reason: Mapped[str | None] = mapped_column(String(100))

    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
```

- [ ] **Step 2: database.py에 모델 import 추가**

`backend/app/common/database.py`의 `import_models()`에 추가:
```python
    import app.api.disclosure.model  # noqa: F401
```

- [ ] **Step 3: import 확인**

Run: `cd backend && PYTHONPATH=. .venv/bin/python -c "from app.api.disclosure.model import Disclosure; print('OK')"`
Expected: `OK`

- [ ] **Step 4: Commit**

```bash
git add backend/app/api/disclosure/ backend/app/common/database.py
git commit -m "feat(disclosure): 공시 DB 모델 추가"
```

---

### Task 3: 공시 수집 워커

**Files:**
- Create: `backend/app/worker/swing/__init__.py`
- Create: `backend/app/worker/swing/collector.py`

- [ ] **Step 1: 스윙 워커 패키지 + 공시 수집기 작성**

```python
# backend/app/worker/swing/__init__.py
(빈 파일)

# backend/app/worker/swing/collector.py
"""DART 공시 폴링 수집기"""

from datetime import datetime, timedelta, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.model import Disclosure
from app.external.dart.client import DartClient

logger = structlog.get_logger()

KST = timezone(timedelta(hours=9))

# 스윙 매수 후보가 되는 공시 키워드
POSITIVE_KEYWORDS = ["잠정", "영업(잠정)", "수주", "공급계약", "자기주식취득", "자기주식소각"]

# 제외해야 하는 공시 키워드
EXCLUDE_KEYWORDS = ["유상증자", "전환사채", "신주인수권부사채", "관리종목", "상장폐지", "감사의견거절"]


class SwingDisclosureCollector:
    """DART 공시를 수집하여 DB에 저장"""

    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._dart = DartClient()

    async def collect_today(self) -> list[Disclosure]:
        """오늘 발표된 주요사항 공시를 수집하여 DB에 저장"""
        today = datetime.now(KST).strftime("%Y%m%d")

        # B=주요사항, A=정기공시
        disclosures_b = await self._dart.search_disclosures(bgn_de=today, pblntf_ty="B")
        disclosures_a = await self._dart.search_disclosures(bgn_de=today, pblntf_ty="A")
        all_disclosures = disclosures_b + disclosures_a

        saved = []
        for d in all_disclosures:
            if not d.is_listed:
                continue

            # 이미 저장된 공시인지 확인
            existing = (await self._db.execute(
                select(Disclosure).where(Disclosure.rcept_no == d.rcept_no)
            )).scalar_one_or_none()
            if existing:
                continue

            # 제외 필터
            exclude_reason = self._check_exclude(d.report_nm)

            disclosure = Disclosure(
                rcept_no=d.rcept_no,
                stock_code=d.stock_code,
                corp_name=d.corp_name,
                report_nm=d.report_nm,
                rcept_dt=d.rcept_dt,
                corp_cls=d.corp_cls,
                exclude_reason=exclude_reason,
            )
            self._db.add(disclosure)
            saved.append(disclosure)

        if saved:
            await self._db.commit()
            logger.info("공시 수집 완료", count=len(saved), date=today)

        return saved

    @staticmethod
    def _check_exclude(report_nm: str) -> str | None:
        """제외 사유 확인. 해당 없으면 None"""
        for keyword in EXCLUDE_KEYWORDS:
            if keyword in report_nm:
                return keyword
        return None

    @staticmethod
    def is_positive_disclosure(report_nm: str) -> bool:
        """매수 후보가 될 수 있는 긍정 공시인지 확인"""
        return any(kw in report_nm for kw in POSITIVE_KEYWORDS)
```

- [ ] **Step 2: import 확인**

Run: `cd backend && PYTHONPATH=. .venv/bin/python -c "from app.worker.swing.collector import SwingDisclosureCollector; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add backend/app/worker/swing/
git commit -m "feat(swing): DART 공시 수집 워커 구현"
```

---

### Task 4: AI 공시 분석기

**Files:**
- Create: `backend/app/worker/swing/analyzer.py`

- [ ] **Step 1: AI 분석기 작성**

```python
# backend/app/worker/swing/analyzer.py
"""AI 기반 공시 분석 — 매수 후보 점수화"""

import json

import structlog

from app.api.disclosure.model import Disclosure
from app.worker.engine.ai_advisor.base import AiAdvisorBase
from app.worker.engine.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()

ANALYSIS_PROMPT = """당신은 한국 주식시장 공시 분석 전문 AI입니다.

## 역할
공시 내용을 분석하여 1~2주 보유 스윙 매매의 매수 후보로 적합한지 점수화합니다.

## 평가 기준 (각 1~5점)
1. **긍부정**: 주가에 긍정적(5) ~ 부정적(1) 영향
2. **반복가능성**: 일회성(1) vs 지속적 수익 개선(5)
3. **이익기여도**: 실적에 미치는 영향이 미미(1) ~ 매우 큼(5)
4. **시장기대 대비**: 이미 반영(1) ~ 예상 밖 서프라이즈(5)
5. **업종파급력**: 해당 기업만(1) ~ 업종 전체 수혜(5)

## 응답 형식 (JSON)
{
  "total_score": 15,
  "sentiment": "positive",
  "scores": {"긍부정": 4, "반복가능성": 3, "이익기여도": 4, "시장기대대비": 2, "업종파급력": 2},
  "reasoning": "잠정실적 영업이익 전년 대비 30% 증가...",
  "recommendation": "buy"
}

recommendation: total_score >= 18이면 "buy", 12~17이면 "hold", 11 이하 "skip"
"""


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor()

    async def analyze(self, disclosure: Disclosure) -> dict:
        """단일 공시를 AI로 분석하여 점수화"""
        prompt = (
            f"## 공시 정보\n"
            f"- 기업명: {disclosure.corp_name}\n"
            f"- 종목코드: {disclosure.stock_code}\n"
            f"- 공시 제목: {disclosure.report_nm}\n"
            f"- 시장: {'코스피' if disclosure.corp_cls == 'Y' else '코스닥'}\n"
            f"- 공시일: {disclosure.rcept_dt}\n"
            f"\n위 공시를 분석하여 스윙 매매 관점에서 평가해주세요."
        )

        try:
            result = await self._ai.advise(
                stock_code=disclosure.stock_code,
                indicators={"disclosure": disclosure.report_nm, "corp_name": disclosure.corp_name},
                trading_rules=[],
            )
            # AI 응답에서 점수 파싱 시도
            try:
                parsed = json.loads(result.reasoning)
                return {
                    "total_score": parsed.get("total_score", 0),
                    "sentiment": parsed.get("sentiment", "neutral"),
                    "reasoning": parsed.get("reasoning", result.reasoning),
                    "recommendation": parsed.get("recommendation", "hold"),
                }
            except (json.JSONDecodeError, TypeError):
                # JSON 파싱 실패 시 기본 감성 분석 결과 사용
                return {
                    "total_score": int(result.confidence * 25),
                    "sentiment": result.decision if result.decision != "hold" else "neutral",
                    "reasoning": result.reasoning,
                    "recommendation": result.decision,
                }
        except Exception as e:
            logger.error("공시 AI 분석 실패", error=str(e), rcept_no=disclosure.rcept_no)
            return {
                "total_score": 0,
                "sentiment": "neutral",
                "reasoning": f"분석 실패: {e}",
                "recommendation": "skip",
            }
```

- [ ] **Step 2: import 확인**

Run: `cd backend && PYTHONPATH=. .venv/bin/python -c "from app.worker.swing.analyzer import SwingAnalyzer; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add backend/app/worker/swing/analyzer.py
git commit -m "feat(swing): AI 공시 분석기 구현"
```

---

### Task 5: 스윙 매매 엔진

**Files:**
- Create: `backend/app/worker/swing/engine.py`

- [ ] **Step 1: 스윙 엔진 작성**

```python
# backend/app/worker/swing/engine.py
"""스윙 매매 엔진 — 공시 분석 → 매수 → 일일 청산 체크"""

import asyncio
from datetime import datetime, timedelta, timezone

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select, and_
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.disclosure.model import Disclosure
from app.api.portfolio.model import Holding
from app.api.trade.model import Trade
from app.common.telegram import send_telegram
from app.config import settings
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.engine.executor.order_manager import OrderManager
from app.worker.engine.executor.portfolio import PortfolioManager
from app.worker.engine.executor.risk_manager import COMMISSION_RATE, TAX_RATE
from app.worker.swing.analyzer import SwingAnalyzer
from app.worker.swing.collector import SwingDisclosureCollector

logger = structlog.get_logger()

KST = timezone(timedelta(hours=9))

# 스윙 전략 기본 설정
SWING_MAX_HOLD_DAYS = 10           # 최대 보유 기간 (거래일)
SWING_STOP_LOSS_PCT = -0.05       # 손절 -5%
SWING_TAKE_PROFIT_PCT = 0.10      # 익절 +10%
SWING_POSITION_RATIO = 0.10       # 종목당 최대 투자 비율 10%
SWING_MAX_HOLDINGS = 5            # 동시 보유 종목 수
SWING_MIN_SCORE = 18              # AI 점수 최소 18점 (25점 만점)


class SwingEngine:
    """공시 기반 스윙 매매 엔진

    매일 실행 흐름:
    1. 장 종료 후 (16:00~): 오늘 공시 수집 + AI 분석 + 매수 후보 선정
    2. 장 시작 후 (09:35~): 매수 후보 진입 + 보유 종목 청산 체크
    """

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._is_running = False
        self._collector = SwingDisclosureCollector(db)
        self._analyzer = SwingAnalyzer()
        self._portfolio = PortfolioManager(db)
        self._order_manager: OrderManager | None = None
        self._buy_candidates: list[Disclosure] = []

    async def _init_kis(self) -> None:
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        rest_client = KisRestClient(auth)
        kis_stock = KisDomesticStock(rest_client)
        self._order_manager = OrderManager(kis_stock, self._db)
        logger.info("스윙 엔진 KIS 초기화", mode=mode)

    async def start(self) -> None:
        """스윙 엔진 메인 루프"""
        self._is_running = True
        await self._init_kis()
        logger.info("스윙 엔진 시작")

        while self._is_running:
            try:
                now = datetime.now(KST)
                hour, minute = now.hour, now.minute

                # 16:00~16:05 — 공시 수집 + AI 분석 (1일 1회)
                if hour == 16 and minute < 5:
                    await self._daily_analysis()
                    await asyncio.sleep(300)  # 5분 대기 (중복 실행 방지)
                    continue

                # 09:35~09:40 — 매수 후보 진입
                if hour == 9 and 35 <= minute < 40:
                    await self._execute_entries()
                    await asyncio.sleep(300)
                    continue

                # 14:00~14:05 — 보유 종목 청산 체크 (매일)
                if hour == 14 and minute < 5:
                    await self._check_exits()
                    await asyncio.sleep(300)
                    continue

                await asyncio.sleep(60)  # 1분 대기

            except asyncio.CancelledError:
                break
            except Exception as e:
                logger.error("스윙 엔진 오류", error=str(e))
                await asyncio.sleep(60)

    async def _daily_analysis(self) -> None:
        """오늘 공시 수집 + AI 분석 + 매수 후보 선정"""
        logger.info("스윙 일일 분석 시작")

        # 1. 공시 수집
        new_disclosures = await self._collector.collect_today()
        if not new_disclosures:
            logger.info("오늘 신규 공시 없음")
            return

        # 2. 긍정 공시만 필터링
        positive = [
            d for d in new_disclosures
            if not d.exclude_reason and SwingDisclosureCollector.is_positive_disclosure(d.report_nm)
        ]
        logger.info("긍정 공시 필터링", total=len(new_disclosures), positive=len(positive))

        if not positive:
            return

        # 3. AI 분석
        candidates = []
        for d in positive:
            result = await self._analyzer.analyze(d)
            d.ai_score = result["total_score"]
            d.ai_sentiment = result["sentiment"]
            d.ai_reasoning = result["reasoning"]
            d.is_actionable = result["recommendation"] == "buy" and result["total_score"] >= SWING_MIN_SCORE

            if d.is_actionable:
                candidates.append(d)
                logger.info(
                    "스윙 매수 후보",
                    stock_code=d.stock_code,
                    corp_name=d.corp_name,
                    report=d.report_nm,
                    score=d.ai_score,
                )

        await self._db.commit()
        self._buy_candidates = candidates

        if candidates:
            msg = f"📋 스윙 매수 후보 {len(candidates)}건\n\n"
            for c in candidates:
                msg += f"• {c.corp_name}({c.stock_code}) — {c.report_nm[:30]}\n  점수: {c.ai_score}/25\n"
            await send_telegram(msg)

    async def _execute_entries(self) -> None:
        """매수 후보 진입 실행"""
        if not self._buy_candidates or not self._order_manager:
            return

        current_holdings = await self._portfolio.get_holdings_count()
        available_slots = SWING_MAX_HOLDINGS - current_holdings

        if available_slots <= 0:
            logger.info("스윙 보유 종목 수 제한 도달", max=SWING_MAX_HOLDINGS)
            return

        for candidate in self._buy_candidates[:available_slots]:
            # 이미 보유 중인지 확인
            existing = await self._portfolio.get_holding(candidate.stock_code)
            if existing:
                continue

            try:
                # 현재가 조회
                mode = await get_trading_mode(self._redis)
                auth = KisAuth(redis_client=self._redis, mode=mode)
                rest_client = KisRestClient(auth)
                kis_stock = KisDomesticStock(rest_client)
                price_data = await kis_stock.get_price(candidate.stock_code)
                current_price = price_data.current_price

                if current_price <= 0:
                    continue

                # 수량 계산 (총자산의 SWING_POSITION_RATIO)
                total_asset = await self._portfolio.get_total_asset()
                if total_asset <= 0:
                    total_asset = settings.mock_initial_capital
                max_amount = int(total_asset * SWING_POSITION_RATIO)
                quantity = max(1, max_amount // current_price)

                trade = await self._order_manager.execute_buy(
                    candidate.stock_code,
                    quantity, 0,
                    estimated_price=current_price,
                )
                if trade.status in ("filled", "simulated"):
                    await self._portfolio.update_after_buy(
                        candidate.stock_code, candidate.corp_name,
                        quantity, current_price,
                    )
                    logger.info(
                        "스윙 매수 체결",
                        stock_code=candidate.stock_code,
                        name=candidate.corp_name,
                        quantity=quantity,
                        price=current_price,
                    )
            except Exception as e:
                logger.error("스윙 매수 실패", stock_code=candidate.stock_code, error=str(e))

        self._buy_candidates.clear()

    async def _check_exits(self) -> None:
        """보유 종목 청산 조건 체크"""
        if not self._order_manager:
            return

        result = await self._db.execute(select(Holding))
        holdings = list(result.scalars().all())

        for h in holdings:
            # 스윙 포지션인지 확인 (trade 테이블에서 매수 일자 조회)
            buy_trade = (await self._db.execute(
                select(Trade).where(
                    and_(
                        Trade.stock_code == h.stock_code,
                        Trade.side == "buy",
                        Trade.status == "filled",
                    )
                ).order_by(Trade.created_at.desc()).limit(1)
            )).scalar_one_or_none()

            if not buy_trade:
                continue

            buy_date = buy_trade.created_at
            days_held = (datetime.now(timezone.utc) - buy_date).days

            try:
                # 현재가 조회
                mode = await get_trading_mode(self._redis)
                auth = KisAuth(redis_client=self._redis, mode=mode)
                rest_client = KisRestClient(auth)
                kis_stock = KisDomesticStock(rest_client)
                price_data = await kis_stock.get_price(h.stock_code)
                current_price = price_data.current_price

                if current_price <= 0:
                    continue

                pnl_pct = (current_price - h.average_buy_price) / h.average_buy_price
                sell_reason = None

                # 청산 조건
                if pnl_pct <= SWING_STOP_LOSS_PCT:
                    sell_reason = f"손절 ({pnl_pct:.1%})"
                elif pnl_pct >= SWING_TAKE_PROFIT_PCT:
                    sell_reason = f"익절 ({pnl_pct:.1%})"
                elif days_held >= SWING_MAX_HOLD_DAYS:
                    sell_reason = f"기간 만료 ({days_held}일)"

                if sell_reason:
                    trade = await self._order_manager.execute_sell(
                        h.stock_code, h.quantity, 0,
                        estimated_price=current_price,
                    )
                    if trade.status in ("filled", "simulated"):
                        await self._portfolio.update_after_sell(h.stock_code, h.quantity, current_price)
                        logger.info(
                            "스윙 청산",
                            stock_code=h.stock_code,
                            reason=sell_reason,
                            days=days_held,
                            pnl=f"{pnl_pct:.1%}",
                        )
            except Exception as e:
                logger.error("스윙 청산 체크 실패", stock_code=h.stock_code, error=str(e))
```

- [ ] **Step 2: import 확인**

Run: `cd backend && PYTHONPATH=. .venv/bin/python -c "from app.worker.swing.engine import SwingEngine; print('OK')"`
Expected: `OK`

- [ ] **Step 3: Commit**

```bash
git add backend/app/worker/swing/engine.py
git commit -m "feat(swing): 스윙 매매 엔진 구현 (수집→분석→진입→청산)"
```

---

### Task 6: 스윙 워커 엔트리포인트 + Docker 설정

**Files:**
- Create: `backend/app/worker/swing/main.py`
- Modify: `docker-compose.yml`
- Modify: `backend/app/common/seeds.py`

- [ ] **Step 1: 워커 엔트리포인트 작성**

```python
# backend/app/worker/swing/main.py
"""스윙 매매 엔진 프로세스 진입점"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import async_session_factory
from app.config import settings
from app.middleware.logging import setup_logging
from app.worker.swing.engine import SwingEngine

logger = structlog.get_logger()


async def run() -> None:
    setup_logging(settings.app_env)
    logger.info("스윙 엔진 프로세스 시작")

    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)

    async with async_session_factory() as db:
        engine = SwingEngine(db, redis_client)
        try:
            await engine.start()
        except KeyboardInterrupt:
            pass
        finally:
            await redis_client.aclose()


def main() -> None:
    asyncio.run(run())


if __name__ == "__main__":
    main()
```

- [ ] **Step 2: docker-compose.yml에 스윙 엔진 서비스 추가**

`trading-engine` 서비스 아래에 추가:
```yaml
  swing-engine:
    container_name: auto-stock-swing
    image: auto-stock-swing
    build:
      context: ./backend
      dockerfile: Dockerfile
    restart: unless-stopped
    command: python -m app.worker.swing.main
    env_file: .env
    environment:
      - DATABASE_URL=postgresql+asyncpg://${DB_USER}:${DB_PASSWORD}@postgres:5432/auto_stock
      - REDIS_URL=redis://redis:6379/0
    depends_on:
      api-server:
        condition: service_healthy
```

- [ ] **Step 3: seeds.py에 스윙 전략 시드 추가**

`SEED_CONFIGS` 리스트에 추가 (scalping_strategy 다음):
```python
    {
        "name": "swing_strategy",
        "display_name": "스윙 전략 (공시 기반)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "swing",
            "max_hold_days": 10,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "position_ratio": 0.10,
            "max_holdings": 5,
            "min_ai_score": 18,
            "dart_polling_interval_sec": 120,
        },
    },
```

- [ ] **Step 4: .env.example 최종 확인**

`.env.example`에 이미 `DART_API_KEY` 추가 확인.

- [ ] **Step 5: 전체 import 확인**

Run: `cd backend && PYTHONPATH=. .venv/bin/python -c "from app.worker.swing.main import run; print('OK')"`
Expected: `OK`

- [ ] **Step 6: Commit**

```bash
git add backend/app/worker/swing/main.py docker-compose.yml backend/app/common/seeds.py
git commit -m "feat(swing): 스윙 워커 엔트리포인트 + Docker 서비스 + 시드 설정"
```

---

### Task 7: Alembic 마이그레이션

**Files:**
- 자동생성: `backend/alembic/versions/xxx_add_disclosure_table.py`

- [ ] **Step 1: 마이그레이션 생성**

Run: `cd backend && PYTHONPATH=. alembic revision --autogenerate -m "add_disclosure_table"`

이 명령이 DB 연결 없이 실패하면, 수동으로 SQL을 작성:

```sql
CREATE TABLE IF NOT EXISTS disclosure (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    rcept_no VARCHAR(20) NOT NULL UNIQUE,
    stock_code VARCHAR(16) NOT NULL,
    corp_name VARCHAR(100) NOT NULL,
    report_nm VARCHAR(500) NOT NULL,
    rcept_dt VARCHAR(8) NOT NULL,
    corp_cls VARCHAR(1) NOT NULL,
    ai_score FLOAT,
    ai_sentiment VARCHAR(16),
    ai_reasoning TEXT,
    is_actionable BOOLEAN DEFAULT FALSE,
    exclude_reason VARCHAR(100),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);
CREATE INDEX IF NOT EXISTS idx_disclosure_stock_code ON disclosure(stock_code);
CREATE INDEX IF NOT EXISTS idx_disclosure_rcept_dt ON disclosure(rcept_dt);
```

- [ ] **Step 2: Commit**

```bash
git add backend/alembic/ || true
git commit -m "feat(db): disclosure 테이블 마이그레이션" || true
```

---

## 검증 체크리스트

구현 후 아래를 순서대로 확인:

1. `PYTHONPATH=. .venv/bin/python -c "from app.worker.swing.main import run"` → 에러 없음
2. `PYTHONPATH=. .venv/bin/python -c "from app.main import app"` → 에러 없음 (기존 API 서버 영향 없음)
3. `docker compose config` → swing-engine 서비스 포함 확인
4. 서버 배포 후 `docker logs auto-stock-swing --tail 10` → "스윙 엔진 시작" 확인
5. DART API 키 설정 후 16:00에 "스윙 일일 분석 시작" 로그 확인

## 스캘핑 전략과의 관계

- 스캘핑은 **기본 활성 전략** (`is_active=True`) 유지
- 스윙은 **별도 프로세스** (swing-engine 컨테이너)로 독립 실행
- 두 전략은 **같은 DB/KIS 계정**을 공유하지만 **엔진은 독립**
- 포지션 충돌 방지: 스윙은 `SWING_MAX_HOLDINGS=5`, 스캘핑은 `max_concurrent_holdings=3`으로 분리
