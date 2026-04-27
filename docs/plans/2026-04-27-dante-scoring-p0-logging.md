# P0: 진입 시점 로깅 정상화 — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Dante 3전략(closing_price · breakout · pullback)의 scanner/engine이 `scan_detail.context`에 진입 시점 score 구성요소·시장 세션·AI 판정을 채우도록 한다. 운영 영향 0.

**Architecture:** 새 헬퍼 4개 (`IndexSessionProvider` · `serialize_ai_assessment` · `extract_score_components` · `build_entry_context`)를 `app/common/market/`와 `app/worker/trading/strategy/_shared/`에 추가하고, 3개 전략 engine의 `record_scan_detail()` 호출부에서 `context=build_entry_context(...)` 인자만 추가한다. 기존 score 계산·정렬·진입 로직은 변경하지 않는다.

**Tech Stack:** FastAPI · SQLAlchemy(async) · pytest · 기존 `KisDomesticStockClient.get_index_change_rate()` 재사용

**Spec:** [docs/specs/2026-04-27-dante-scoring-redesign-design.md](../specs/2026-04-27-dante-scoring-redesign-design.md) §4

---

## File Structure

| 경로 | 책임 | 신규/수정 |
|---|---|---|
| `backend/app/common/market/index_session.py` | KOSPI/KOSDAQ 등락률 5분 메모리 캐시 fetcher | 신규 |
| `backend/app/worker/trading/strategy/_shared/__init__.py` | shared 패키지 초기화 | 신규 |
| `backend/app/worker/trading/strategy/_shared/entry_context.py` | `build_entry_context()` + 전략 dispatcher + AI/score serializer | 신규 |
| `backend/app/worker/trading/strategy/closing_price/engine.py` | `record_scan_detail()` 호출부에 `context=` 추가 | 수정 |
| `backend/app/worker/trading/strategy/pullback/engine.py` | 동일 | 수정 |
| `backend/tests/common/market/test_index_session.py` | 캐시 fetcher 단위 테스트 | 신규 |
| `backend/tests/worker/trading/strategy/_shared/test_entry_context.py` | dispatcher · serializer 단위 테스트 | 신규 |

> `breakout` 전략은 `closing_price/engine.py`의 분기 안에 살고 있다 (별도 engine 파일 없음). 그래서 수정 파일 수는 2개.

---

## Task 1: KOSPI/KOSDAQ 세션 fetcher (메모리 캐시)

**Files:**
- Create: `backend/app/common/market/index_session.py`
- Test: `backend/tests/common/market/test_index_session.py`

- [ ] **Step 1: 실패 테스트 작성 — 첫 fetch는 KIS 호출, 두 번째 fetch(5분 이내)는 캐시 사용**

```python
# backend/tests/common/market/test_index_session.py
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock

import pytest

from app.common.market.index_session import IndexSession, IndexSessionProvider


@pytest.mark.asyncio
async def test_fetch_caches_within_ttl():
    client = AsyncMock()
    client.get_index_change_rate = AsyncMock(side_effect=[-1.42, -0.85])
    now = datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc)
    provider = IndexSessionProvider(client, ttl=timedelta(minutes=5), now_fn=lambda: now)

    first = await provider.fetch()
    second = await provider.fetch()

    assert first == IndexSession(kospi_change_pct=-1.42, kosdaq_change_pct=-0.85)
    assert second == first
    assert client.get_index_change_rate.await_count == 2  # 첫 fetch만, KOSPI + KOSDAQ 두 번


@pytest.mark.asyncio
async def test_fetch_refreshes_after_ttl():
    client = AsyncMock()
    client.get_index_change_rate = AsyncMock(side_effect=[-1.42, -0.85, +0.30, +0.10])
    base = datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc)
    times = iter([base, base + timedelta(minutes=6)])
    provider = IndexSessionProvider(client, ttl=timedelta(minutes=5), now_fn=lambda: next(times))

    first = await provider.fetch()
    second = await provider.fetch()

    assert first.kospi_change_pct == -1.42
    assert second.kospi_change_pct == +0.30
    assert client.get_index_change_rate.await_count == 4
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `cd backend && source .venv/bin/activate && pytest tests/common/market/test_index_session.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.common.market.index_session'`

- [ ] **Step 3: 최소 구현**

```python
# backend/app/common/market/index_session.py
"""KOSPI/KOSDAQ 지수 등락률을 짧게 메모리 캐시하는 fetcher.

진입 시점 컨텍스트(`scan_detail.context.session`)를 채우는 데 사용한다.
`KisDomesticStockClient.get_index_change_rate`는 매 호출마다 KIS REST를 때리므로
같은 스캔 사이클에서 후보 N건이 모두 한 번씩 호출하면 부하가 N배가 된다.
TTL 기본 5분으로 한 사이클당 1회만 실호출되도록 한다.
"""

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Protocol


class _IndexClient(Protocol):
    async def get_index_change_rate(self, index_code: str = "0001") -> float: ...


@dataclass(frozen=True)
class IndexSession:
    kospi_change_pct: float
    kosdaq_change_pct: float


class IndexSessionProvider:
    def __init__(
        self,
        client: _IndexClient,
        ttl: timedelta = timedelta(minutes=5),
        *,
        now_fn: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._client = client
        self._ttl = ttl
        self._now_fn = now_fn
        self._cached: IndexSession | None = None
        self._cached_at: datetime | None = None

    async def fetch(self) -> IndexSession:
        now = self._now_fn()
        if self._cached and self._cached_at and (now - self._cached_at) < self._ttl:
            return self._cached
        kospi = await self._client.get_index_change_rate("0001")
        kosdaq = await self._client.get_index_change_rate("1001")
        self._cached = IndexSession(kospi_change_pct=kospi, kosdaq_change_pct=kosdaq)
        self._cached_at = now
        return self._cached
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `pytest tests/common/market/test_index_session.py -v`
Expected: 2 passed

- [ ] **Step 5: 커밋**

```bash
git add backend/app/common/market/index_session.py backend/tests/common/market/test_index_session.py
git commit -m "feat(market): add IndexSessionProvider with 5min memory cache for KOSPI/KOSDAQ change rates"
```

---

## Task 2: AI assessment serializer (전략별 dispatcher)

**Files:**
- Create: `backend/app/worker/trading/strategy/_shared/__init__.py` (빈 파일)
- Create: `backend/app/worker/trading/strategy/_shared/entry_context.py` (이번 task에선 serializer 부분만)
- Test: `backend/tests/worker/trading/strategy/_shared/test_entry_context.py`

- [ ] **Step 1: 실패 테스트 작성**

```python
# backend/tests/worker/trading/strategy/_shared/test_entry_context.py
from app.worker.trading.ai_advisor.base import (
    ClosingPriceAssessment,
    PullbackAssessment,
)
from app.worker.trading.strategy._shared.entry_context import (
    serialize_ai_assessment,
)


def test_serialize_closing_price_assessment():
    a = ClosingPriceAssessment(
        verdict="buy_ok", reason="강한 마감", confidence=0.78, gap_up_probability="high"
    )

    result = serialize_ai_assessment(a)

    assert result == {
        "verdict": "buy_ok",
        "confidence": 0.78,
        "reason": "강한 마감",
        "extra": {"gap_up_probability": "high"},
    }


def test_serialize_pullback_assessment():
    a = PullbackAssessment(
        verdict="buy_ok", reason="2차 눌림 후 반등 확인", bounce_score=82, confidence=0.71
    )

    result = serialize_ai_assessment(a)

    assert result == {
        "verdict": "buy_ok",
        "confidence": 0.71,
        "reason": "2차 눌림 후 반등 확인",
        "extra": {"bounce_score": 82},
    }


def test_serialize_none_returns_none():
    assert serialize_ai_assessment(None) is None
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `pytest tests/worker/trading/strategy/_shared/test_entry_context.py -v`
Expected: FAIL — `ModuleNotFoundError`

- [ ] **Step 3: 최소 구현**

```python
# backend/app/worker/trading/strategy/_shared/__init__.py
```

```python
# backend/app/worker/trading/strategy/_shared/entry_context.py
"""진입 시점 컨텍스트(`scan_detail.context`)를 조립하는 헬퍼.

3전략(closing_price · breakout · pullback) engine이 `record_scan_detail` 호출 시
`context=build_entry_context(...)` 한 줄로 spec §4.2의 JSON 스키마를 채울 수 있게 한다.

순수 함수 + 데이터 변환만 — DB · KIS API · 시간 의존성 없음.
"""

from typing import Any

from app.worker.trading.ai_advisor.base import (
    ClosingPriceAssessment,
    PullbackAssessment,
)


def serialize_ai_assessment(
    assessment: ClosingPriceAssessment | PullbackAssessment | None,
) -> dict[str, Any] | None:
    """AI advisor 결과 dataclass → spec §4.2 `context.ai` 스키마 dict.

    공통 키(verdict/confidence/reason)는 평탄하게, 전략별 키는 `extra`에 넣는다.
    """
    if assessment is None:
        return None
    if isinstance(assessment, ClosingPriceAssessment):
        return {
            "verdict": assessment.verdict,
            "confidence": assessment.confidence,
            "reason": assessment.reason,
            "extra": {"gap_up_probability": assessment.gap_up_probability},
        }
    if isinstance(assessment, PullbackAssessment):
        return {
            "verdict": assessment.verdict,
            "confidence": assessment.confidence,
            "reason": assessment.reason,
            "extra": {"bounce_score": assessment.bounce_score},
        }
    raise TypeError(f"Unsupported assessment type: {type(assessment).__name__}")
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `pytest tests/worker/trading/strategy/_shared/test_entry_context.py -v`
Expected: 3 passed

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/strategy/_shared/__init__.py backend/app/worker/trading/strategy/_shared/entry_context.py backend/tests/worker/trading/strategy/_shared/__init__.py backend/tests/worker/trading/strategy/_shared/test_entry_context.py
git commit -m "feat(strategy): add AI assessment serializer for closing_price/pullback"
```

> 참고: `breakout` 전략은 별도 Assessment dataclass가 없고, `closing_price` engine이 `BreakoutScanner` 분기를 같이 들고 있어 ai_advisor도 closing_price 경로를 공유한다. Task 6에서 확인 시 별도 `BreakoutAssessment`가 발견되면 이 serializer에 분기 추가.

---

## Task 3: Score components extractor (전략별 dispatcher)

**Files:**
- Modify: `backend/app/worker/trading/strategy/_shared/entry_context.py` (이전 Task에서 만든 파일)
- Modify: `backend/tests/worker/trading/strategy/_shared/test_entry_context.py`

- [ ] **Step 1: 실패 테스트 추가**

```python
# 파일 끝에 추가
from app.worker.trading.strategy._shared.entry_context import (
    extract_score_components,
)
from app.worker.trading.strategy.closing_price.scanner import ClosingPriceCandidate
from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutCandidate
from app.worker.trading.strategy.pullback.scanner import PullbackCandidate


def test_extract_closing_price_components():
    c = ClosingPriceCandidate(
        stock_code="000990", stock_name="DB하이텍",
        current_price=126800, prev_close=120000, today_high=127000,
        today_volume=100, prev_volume=200,
        volume_ratio=0.5, high_change_pct=0.10,
        ma120=110000, bb_lower=115000, trading_value=10_000_000_000,
        score=72.5, detail="",
    )

    result = extract_score_components("closing_price", c)

    assert result["volume_ratio"] == 0.5
    assert result["high_change_pct"] == 0.10
    assert result["trading_value"] == 10_000_000_000
    assert result["total_score"] == 72.5
    # bb_proximity는 raw 입력에 없으므로 키 자체가 없거나 None — 둘 다 허용
    assert "bb_proximity" in result


def test_extract_breakout_components():
    c = BreakoutCandidate(
        stock_code="412570", stock_name="TIGER 2차전지",
        current_price=2590, prev_close=2400, today_high=2600,
        today_volume=1_000_000, prev_volume=400_000,
        volume_ratio=2.5, change_rate=0.079, high_20d=2600,
        close_vs_high=0.99, trading_value=5_000_000_000,
        score=88.0, detail="",
    )

    result = extract_score_components("breakout", c)

    assert result["change_rate"] == 0.079
    assert result["volume_ratio"] == 2.5
    assert result["close_vs_high"] == 0.99
    assert result["total_score"] == 88.0


def test_extract_pullback_components():
    c = PullbackCandidate(
        stock_code="027360", stock_name="아주IB투자",
        current_price=14150, prev_close=14000, today_high=14500,
        high_change_pct=0.10, pullback_pct=0.07,
        trading_value=200_000_000_000,
        ma5=13800.0, ma20=13200.0,
        score=100.0, detail="",
    )

    result = extract_score_components("pullback", c)

    assert result["high_change_pct"] == 0.10
    assert result["pullback_pct"] == 0.07
    assert result["trading_value"] == 200_000_000_000
    assert result["total_score"] == 100.0


def test_extract_unknown_strategy_raises():
    import pytest
    with pytest.raises(ValueError, match="unsupported strategy_type"):
        extract_score_components("unknown", object())
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `pytest tests/worker/trading/strategy/_shared/test_entry_context.py -v`
Expected: 4 FAIL (ImportError 또는 NameError on `extract_score_components`). Pullback dataclass의 필드명이 다르면 (`pullback_pct` 대신 `pullback_deviation` 등) 테스트 작성 시 실제 dataclass에 맞게 보정.

> **확인 절차**: `grep -n "@dataclass" backend/app/worker/trading/strategy/pullback/scanner.py` 후 `PullbackCandidate` 필드 목록을 보고 테스트의 인자 이름을 일치시킨다. raw 입력 필드는 그대로 score_components dict 키로 노출한다.

- [ ] **Step 3: 구현 추가 (entry_context.py에 함수 추가)**

```python
# entry_context.py에 추가
from typing import Any

from app.worker.trading.strategy.closing_price.scanner import ClosingPriceCandidate
from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutCandidate
from app.worker.trading.strategy.pullback.scanner import PullbackCandidate


def extract_score_components(strategy_type: str, candidate: Any) -> dict[str, Any]:
    """전략별 candidate dataclass → spec §4.2 `context.score_components` dict.

    raw 입력(거래량비/등락률 등)과 종합 점수(total_score)를 모두 포함한다.
    개별 항목 점수(volume_score/high_score 등)는 P3에서 신 score 비교 시 추가.
    """
    if strategy_type == "closing_price":
        if not isinstance(candidate, ClosingPriceCandidate):
            raise TypeError(f"expected ClosingPriceCandidate, got {type(candidate).__name__}")
        # bb_proximity는 candidate dataclass에 없으므로 None (P3에서 dataclass 확장 시 보강)
        return {
            "volume_ratio": candidate.volume_ratio,
            "high_change_pct": candidate.high_change_pct,
            "bb_proximity": None,
            "trading_value": candidate.trading_value,
            "total_score": candidate.score,
        }
    if strategy_type == "breakout":
        if not isinstance(candidate, BreakoutCandidate):
            raise TypeError(f"expected BreakoutCandidate, got {type(candidate).__name__}")
        return {
            "change_rate": candidate.change_rate,
            "volume_ratio": candidate.volume_ratio,
            "close_vs_high": candidate.close_vs_high,
            "trading_value": candidate.trading_value,
            "total_score": candidate.score,
        }
    if strategy_type == "pullback":
        if not isinstance(candidate, PullbackCandidate):
            raise TypeError(f"expected PullbackCandidate, got {type(candidate).__name__}")
        # 실제 dataclass 필드명은 pullback/scanner.py 확인 후 일치시킴
        return {
            "high_change_pct": candidate.high_change_pct,
            "pullback_pct": getattr(candidate, "pullback_pct", None),
            "trading_value": candidate.trading_value,
            "total_score": candidate.score,
        }
    raise ValueError(f"unsupported strategy_type: {strategy_type}")
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `pytest tests/worker/trading/strategy/_shared/test_entry_context.py -v`
Expected: 모든 테스트 pass. 실패 시 PullbackCandidate 실제 필드명 차이일 가능성 — `pullback/scanner.py:14`부터 확인.

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/strategy/_shared/entry_context.py backend/tests/worker/trading/strategy/_shared/test_entry_context.py
git commit -m "feat(strategy): add score_components extractor (closing_price/breakout/pullback)"
```

---

## Task 4: `build_entry_context()` 통합 함수

**Files:**
- Modify: `backend/app/worker/trading/strategy/_shared/entry_context.py`
- Modify: `backend/tests/worker/trading/strategy/_shared/test_entry_context.py`

- [ ] **Step 1: 실패 테스트 추가**

```python
# 파일 끝에 추가
from datetime import datetime, timezone
from app.common.market.index_session import IndexSession
from app.worker.trading.strategy._shared.entry_context import build_entry_context


def test_build_entry_context_candidate_phase_no_ai():
    c = ClosingPriceCandidate(
        stock_code="000990", stock_name="DB하이텍",
        current_price=126800, prev_close=120000, today_high=127000,
        today_volume=100, prev_volume=200,
        volume_ratio=0.5, high_change_pct=0.10,
        ma120=110000, bb_lower=115000, trading_value=10_000_000_000,
        score=72.5, detail="",
    )
    session = IndexSession(kospi_change_pct=-1.42, kosdaq_change_pct=-0.85)
    captured_at = datetime(2026, 4, 28, 6, 20, 0, tzinfo=timezone.utc)

    result = build_entry_context(
        strategy_type="closing_price",
        candidate=c,
        session=session,
        captured_phase="candidate",
        captured_at=captured_at,
        trading_minute_kst="15:20",
        ai_assessment=None,
    )

    assert result["captured_at"] == "2026-04-28T06:20:00+00:00"
    assert result["captured_phase"] == "candidate"
    assert result["session"] == {
        "kospi_change_pct": -1.42,
        "kosdaq_change_pct": -0.85,
        "trading_minute_kst": "15:20",
    }
    assert result["score_components"]["volume_ratio"] == 0.5
    assert result["ai"] is None
    assert result["shadow"] is None  # P3에서 채움


def test_build_entry_context_ai_pass_phase_with_assessment():
    c = ClosingPriceCandidate(
        stock_code="000990", stock_name="DB하이텍",
        current_price=126800, prev_close=120000, today_high=127000,
        today_volume=100, prev_volume=200,
        volume_ratio=0.5, high_change_pct=0.10,
        ma120=110000, bb_lower=115000, trading_value=10_000_000_000,
        score=72.5, detail="",
    )
    session = IndexSession(kospi_change_pct=+0.30, kosdaq_change_pct=+0.10)
    a = ClosingPriceAssessment(
        verdict="buy_ok", reason="강한 마감", confidence=0.78, gap_up_probability="high"
    )

    result = build_entry_context(
        strategy_type="closing_price",
        candidate=c,
        session=session,
        captured_phase="ai_pass",
        captured_at=datetime(2026, 4, 28, 6, 22, 0, tzinfo=timezone.utc),
        trading_minute_kst="15:22",
        ai_assessment=a,
    )

    assert result["ai"]["verdict"] == "buy_ok"
    assert result["ai"]["confidence"] == 0.78
    assert result["captured_phase"] == "ai_pass"
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `pytest tests/worker/trading/strategy/_shared/test_entry_context.py::test_build_entry_context_candidate_phase_no_ai -v`
Expected: FAIL — `ImportError: cannot import name 'build_entry_context'`

- [ ] **Step 3: 구현 추가**

```python
# entry_context.py 끝에 추가
from datetime import datetime
from app.common.market.index_session import IndexSession


def build_entry_context(
    *,
    strategy_type: str,
    candidate: Any,
    session: IndexSession,
    captured_phase: str,
    captured_at: datetime,
    trading_minute_kst: str,
    ai_assessment: ClosingPriceAssessment | PullbackAssessment | None,
) -> dict[str, Any]:
    """spec §4.2의 `scan_detail.context` 스키마를 채워 반환.

    P3에서 신 score / 신 게이트가 들어오면 `shadow` 키에 dict를 채울 예정 — 현재는 None.
    """
    return {
        "captured_at": captured_at.isoformat(),
        "captured_phase": captured_phase,
        "session": {
            "kospi_change_pct": session.kospi_change_pct,
            "kosdaq_change_pct": session.kosdaq_change_pct,
            "trading_minute_kst": trading_minute_kst,
        },
        "score_components": extract_score_components(strategy_type, candidate),
        "ai": serialize_ai_assessment(ai_assessment),
        "shadow": None,
    }
```

- [ ] **Step 4: 테스트 통과 확인**

Run: `pytest tests/worker/trading/strategy/_shared/test_entry_context.py -v`
Expected: 모든 테스트 pass

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/strategy/_shared/entry_context.py backend/tests/worker/trading/strategy/_shared/test_entry_context.py
git commit -m "feat(strategy): add build_entry_context aggregator for scan_detail.context"
```

---

## Task 5: closing_price engine 통합

**Files:**
- Modify: `backend/app/worker/trading/strategy/closing_price/engine.py`
- Test: 통합 테스트는 기존 engine 테스트 재사용 + DB 라이트가 새 키를 포함하는지 spy로 검증

> 이 task는 closing_price + breakout 두 분기를 같은 engine 파일에서 함께 다룬다. AI advisor 결과 객체를 caching하기 위해 engine 내부 상태에 dict를 추가한다.

- [ ] **Step 1: 실패 테스트 작성 — `record_scan_detail`이 `context` 키를 받는지 확인 (spy 패턴)**

```python
# backend/tests/worker/trading/strategy/closing_price/test_engine_context_logging.py
from unittest.mock import AsyncMock, patch

import pytest

# 이 테스트는 closing_price engine의 record_scan_detail 호출이
# context 인자를 항상 spec §4.2 키 셋으로 채우는지 검증한다.
# 실제 KIS/AI/DB는 모두 mock — 호출 인자만 본다.

@pytest.mark.asyncio
async def test_candidate_phase_records_context():
    """candidate phase 기록 시 context.captured_phase == 'candidate', ai is None."""
    # NOTE: 실 engine은 다수 의존성을 가진다.
    # 이 테스트는 engine._record_phase(...) 같은 단일 책임 헬퍼로 추출한 뒤
    # 그것만 단위 테스트한다 (Step 3에서 헬퍼 추출).
    from app.worker.trading.strategy.closing_price.engine import _build_candidate_context

    captured = _build_candidate_context(
        candidate=_fake_closing_candidate(),
        session=_fake_session(),
        captured_at_kst="15:20",
        ai_assessment=None,
    )

    assert captured["captured_phase"] == "candidate"
    assert captured["ai"] is None
    assert captured["session"]["kospi_change_pct"] == -1.42


def _fake_closing_candidate():
    from app.worker.trading.strategy.closing_price.scanner import ClosingPriceCandidate
    return ClosingPriceCandidate(
        stock_code="000990", stock_name="DB하이텍",
        current_price=126800, prev_close=120000, today_high=127000,
        today_volume=100, prev_volume=200,
        volume_ratio=0.5, high_change_pct=0.10,
        ma120=110000, bb_lower=115000, trading_value=10_000_000_000,
        score=72.5, detail="",
    )


def _fake_session():
    from app.common.market.index_session import IndexSession
    return IndexSession(kospi_change_pct=-1.42, kosdaq_change_pct=-0.85)
```

- [ ] **Step 2: 테스트 실패 확인**

Run: `pytest tests/worker/trading/strategy/closing_price/test_engine_context_logging.py -v`
Expected: FAIL — `ImportError: cannot import name '_build_candidate_context'`

- [ ] **Step 3: engine.py에 헬퍼 추출 + 호출부 수정**

`backend/app/worker/trading/strategy/closing_price/engine.py` 상단 import 추가:

```python
from datetime import datetime, timezone

from app.common.market.index_session import IndexSession, IndexSessionProvider
from app.worker.trading.strategy._shared.entry_context import build_entry_context
```

engine 클래스 안에 헬퍼 추가 (사설 메서드 또는 모듈 함수):

```python
def _build_candidate_context(
    *,
    candidate,
    session: IndexSession,
    captured_at_kst: str,
    ai_assessment=None,
):
    """candidate/ai_pass/entry phase 기록 시 spec §4.2 context dict 생성.

    captured_phase는 호출자가 ai_assessment 유무로 결정 — None이면 'candidate',
    있으면 호출자가 명시.
    """
    strategy_type = "closing_price" if isinstance(candidate, _ClosingPriceCandidate) else "breakout"
    return build_entry_context(
        strategy_type=strategy_type,
        candidate=candidate,
        session=session,
        captured_phase="candidate" if ai_assessment is None else "ai_pass",
        captured_at=datetime.now(timezone.utc),
        trading_minute_kst=captured_at_kst,
        ai_assessment=ai_assessment,
    )
```

> `_ClosingPriceCandidate`는 같은 모듈에서 이미 import. `_BreakoutCandidate`도 마찬가지. 분기는 isinstance로.

engine `_run_scan` (또는 동일 역할 메서드) 내 `record_scan_detail()` 호출부 5곳(line 339·368·382·395·617 등 — 실제 라인은 `grep -n "record_scan_detail" closing_price/engine.py`로 확인)에 `context=` 인자 추가. AI assessment dict는 scanner→ai_advisor 흐름에서 결과를 stock_code별로 캐싱한 뒤(line 358 부근의 `verdict = ai_results.get(c.stock_code)` 위치) 같은 dict를 같이 들고 있으면 됨.

호출부 변경 패턴 (candidate phase, line 339 예시):

```python
# 변경 전
await record_scan_detail(
    self._db,
    scan_log_id=scan_log.id,
    stock_code=c.stock_code,
    stock_name=c.stock_name,
    phase="candidate",
    score=c.score,
    detail=c.detail[:200],
    trading_mode=self._trading_mode,
    strategy_type=self._strategy_type,
    pipeline_id=pipe_id,
)

# 변경 후
await record_scan_detail(
    self._db,
    scan_log_id=scan_log.id,
    stock_code=c.stock_code,
    stock_name=c.stock_name,
    phase="candidate",
    score=c.score,
    detail=c.detail[:200],
    trading_mode=self._trading_mode,
    strategy_type=self._strategy_type,
    pipeline_id=pipe_id,
    context=_build_candidate_context(
        candidate=c,
        session=session,
        captured_at_kst=session_kst_minute,
        ai_assessment=None,  # candidate phase는 AI 평가 전
    ),
)
```

scan loop 시작 시 한 번만 fetch:

```python
session = await self._index_session_provider.fetch()
session_kst_minute = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=9))).strftime("%H:%M")
```

`self._index_session_provider`는 engine `__init__`에서 의존성 주입(KIS client wrap):

```python
self._index_session_provider = IndexSessionProvider(self._kis.domestic_stock)
```

ai_pass / ai_block / max_holdings_block / entry_approved 호출부에는 `ai_assessment=ai_assessments_by_code.get(c.stock_code)` 추가. `ai_assessments_by_code`는 ai_advisor 호출 직후에 dict 채움.

- [ ] **Step 4: 테스트 통과 확인 + 기존 engine 테스트 회귀 확인**

Run: `pytest tests/worker/trading/strategy/closing_price/ -v`
Expected: 신규 테스트 pass + 기존 engine 테스트 pass (회귀 없음)

추가 회귀 확인:

```bash
ruff check app/worker/trading/strategy/closing_price/ app/worker/trading/strategy/_shared/
mypy app/worker/trading/strategy/closing_price/
```

Expected: 통과

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/strategy/closing_price/engine.py backend/tests/worker/trading/strategy/closing_price/test_engine_context_logging.py
git commit -m "feat(closing_price): fill scan_detail.context with score_components/session/ai"
```

---

## Task 6: breakout 분기 검증 (closing_price engine 안)

**Files:**
- Modify (필요 시): `backend/app/worker/trading/strategy/closing_price/engine.py` (이미 Task 5에서 isinstance 분기로 두 전략을 함께 처리)
- Test: `backend/tests/worker/trading/strategy/closing_price/test_engine_context_logging.py`에 breakout 케이스 추가

- [ ] **Step 1: 실패 테스트 추가 — breakout candidate에서 context.score_components가 breakout 키 셋(change_rate/close_vs_high)을 가지는지**

```python
# 동일 파일 끝에 추가
def test_candidate_phase_breakout_records_breakout_components():
    from app.worker.trading.strategy.closing_price.engine import _build_candidate_context
    from app.worker.trading.strategy.closing_price.breakout_scanner import BreakoutCandidate

    bc = BreakoutCandidate(
        stock_code="412570", stock_name="TIGER 2차전지",
        current_price=2590, prev_close=2400, today_high=2600,
        today_volume=1_000_000, prev_volume=400_000,
        volume_ratio=2.5, change_rate=0.079, high_20d=2600,
        close_vs_high=0.99, trading_value=5_000_000_000,
        score=88.0, detail="",
    )

    ctx = _build_candidate_context(
        candidate=bc, session=_fake_session(),
        captured_at_kst="15:20", ai_assessment=None,
    )

    assert "change_rate" in ctx["score_components"]
    assert "close_vs_high" in ctx["score_components"]
    assert ctx["score_components"]["change_rate"] == 0.079
```

- [ ] **Step 2: 테스트 실행**

Run: `pytest tests/worker/trading/strategy/closing_price/test_engine_context_logging.py::test_candidate_phase_breakout_records_breakout_components -v`
Expected: Task 5의 isinstance 분기가 옳다면 PASS. FAIL이면 분기 누락.

- [ ] **Step 3: 필요한 경우만 분기 보정**

Task 5에서 `strategy_type = "closing_price" if isinstance(candidate, _ClosingPriceCandidate) else "breakout"` 분기가 정확하면 추가 변경 불필요. AI assessment 직렬화는 `BreakoutAssessment`가 별도 존재하면 Task 2 serializer에 분기 추가 후 같이 커밋.

확인 명령:

```bash
grep -rn "class BreakoutAssessment\|class.*Breakout.*Assessment" backend/app/worker/trading/ai_advisor/
```

발견되면 `serialize_ai_assessment()`에 isinstance 분기 추가 + serializer 단위 테스트 추가. 발견되지 않으면 closing_price와 동일한 `ClosingPriceAssessment`를 공유한다는 뜻 — 별도 변경 없음.

- [ ] **Step 4: 통합 회귀**

```bash
pytest tests/worker/trading/strategy/closing_price/ -v
ruff check app/worker/trading/strategy/closing_price/
```

Expected: 모두 pass

- [ ] **Step 5: 커밋**

```bash
git add backend/tests/worker/trading/strategy/closing_price/test_engine_context_logging.py
# (serializer 분기를 추가했다면 entry_context.py와 그 테스트도 포함)
git commit -m "feat(breakout): verify scan_detail.context filled in breakout branch"
```

---

## Task 7: pullback engine 통합

**Files:**
- Modify: `backend/app/worker/trading/strategy/pullback/engine.py`
- Test: `backend/tests/worker/trading/strategy/pullback/test_engine_context_logging.py`

- [ ] **Step 1: 실패 테스트 작성**

```python
# backend/tests/worker/trading/strategy/pullback/test_engine_context_logging.py

def test_pullback_candidate_context_has_pullback_components():
    from app.worker.trading.strategy.pullback.engine import _build_candidate_context
    from app.worker.trading.strategy.pullback.scanner import PullbackCandidate
    from app.common.market.index_session import IndexSession

    c = PullbackCandidate(
        stock_code="027360", stock_name="아주IB투자",
        current_price=14150, prev_close=14000, today_high=14500,
        high_change_pct=0.10, pullback_pct=0.07,
        trading_value=200_000_000_000,
        ma5=13800.0, ma20=13200.0,
        score=100.0, detail="",
    )
    session = IndexSession(kospi_change_pct=+0.30, kosdaq_change_pct=+0.10)

    ctx = _build_candidate_context(
        candidate=c, session=session,
        captured_at_kst="15:20", ai_assessment=None,
    )

    assert ctx["captured_phase"] == "candidate"
    assert ctx["score_components"]["high_change_pct"] == 0.10
    assert ctx["score_components"]["pullback_pct"] == 0.07
    assert ctx["session"]["kospi_change_pct"] == +0.30
```

> PullbackCandidate 실제 필드명이 다르면 (예: `pullback_deviation`이 본 dataclass에 있고 `pullback_pct`는 없는 경우) `pullback/scanner.py`를 직접 보고 테스트와 extractor를 일치시킴.

- [ ] **Step 2: 테스트 실패 확인**

Run: `pytest tests/worker/trading/strategy/pullback/test_engine_context_logging.py -v`
Expected: FAIL — `ImportError`

- [ ] **Step 3: pullback/engine.py 수정**

상단 import 추가:

```python
from datetime import datetime, timezone, timedelta

from app.common.market.index_session import IndexSession, IndexSessionProvider
from app.worker.trading.strategy._shared.entry_context import build_entry_context
```

헬퍼 추가 (모듈 함수 또는 클래스 사설 메서드):

```python
def _build_candidate_context(
    *,
    candidate,
    session: IndexSession,
    captured_at_kst: str,
    ai_assessment=None,
):
    return build_entry_context(
        strategy_type="pullback",
        candidate=candidate,
        session=session,
        captured_phase="candidate" if ai_assessment is None else "ai_pass",
        captured_at=datetime.now(timezone.utc),
        trading_minute_kst=captured_at_kst,
        ai_assessment=ai_assessment,
    )
```

`__init__`에서:

```python
self._index_session_provider = IndexSessionProvider(self._kis.domestic_stock)
```

`record_scan_detail()` 호출부(line 327·354·368·381·413 — 실제 위치는 grep 확인) 모두에 `context=_build_candidate_context(candidate=c, session=session, captured_at_kst=session_kst_minute, ai_assessment=ai_assessments_by_code.get(c.stock_code))` 추가.

scan loop 진입 시 한 번:

```python
session = await self._index_session_provider.fetch()
session_kst_minute = datetime.now(timezone.utc).astimezone(timezone(timedelta(hours=9))).strftime("%H:%M")
```

ai_advisor 결과를 dict로 캐싱:

```python
ai_assessments_by_code: dict[str, PullbackAssessment] = {}
# (ai_advisor 호출 루프 안)
ai_assessments_by_code[c.stock_code] = assessment
```

- [ ] **Step 4: 테스트 통과 확인 + 회귀**

Run: `pytest tests/worker/trading/strategy/pullback/ -v && ruff check app/worker/trading/strategy/pullback/`
Expected: 모두 pass

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/strategy/pullback/engine.py backend/tests/worker/trading/strategy/pullback/test_engine_context_logging.py
git commit -m "feat(pullback): fill scan_detail.context with score_components/session/ai"
```

---

## Task 8: 운영 검증 SQL + Phase 종료 게이트

**Files:**
- Create: `docs/runbooks/dante-scoring-p0-verification.md` (한 페이지짜리 검증 룰북)

- [ ] **Step 1: 검증 룰북 작성**

```markdown
# P0 운영 검증 — Dante 3전략 진입 시점 로깅

머지 후 1~2 거래일 내 다음 SQL을 운영 DB에서 실행하여 합격선을 만족하는지 확인.

## SQL 1 — context가 모두 채워졌는가

```sql
SELECT strategy_type, phase,
       COUNT(*) AS total,
       SUM(CASE WHEN context::text <> 'null' THEN 1 ELSE 0 END) AS with_context,
       ROUND(100.0 * SUM(CASE WHEN context::text <> 'null' THEN 1 ELSE 0 END) / COUNT(*), 1) AS pct
FROM scan_detail
WHERE strategy_type IN ('closing_price','breakout','pullback')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
GROUP BY 1,2
ORDER BY 1,2;
```

**합격선**: phase ∈ {candidate, ai_pass, entry, entry_approved} 의 pct = 100.0%.
quality_block / max_holdings_block 등 제외 phase는 null이어도 무방 (이번 task 범위 밖).

## SQL 2 — 키 셋 누락 없는가 (closing_price 예시)

```sql
SELECT COUNT(*) AS missing
FROM scan_detail
WHERE strategy_type = 'closing_price'
  AND phase IN ('candidate','ai_pass','entry_approved')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
  AND (
      (context::jsonb -> 'session' -> 'kospi_change_pct') IS NULL
   OR (context::jsonb -> 'score_components' -> 'volume_ratio') IS NULL
   OR (context::jsonb -> 'captured_phase') IS NULL
  );
```

**합격선**: 0.

breakout / pullback 도 동일 패턴, 전략별 score_components 키만 교체:
- breakout: change_rate / volume_ratio / close_vs_high
- pullback: high_change_pct / pullback_pct / trading_value

## SQL 3 — AI 키가 ai_pass 이후 phase에서 채워지는가

```sql
SELECT phase, COUNT(*) AS total,
       SUM(CASE WHEN context::jsonb -> 'ai' IS NOT NULL
                 AND context::jsonb -> 'ai' <> 'null'::jsonb
            THEN 1 ELSE 0 END) AS with_ai
FROM scan_detail
WHERE strategy_type IN ('closing_price','breakout','pullback')
  AND phase IN ('ai_pass','entry_approved','entry')
  AND created_at >= (CURRENT_DATE - INTERVAL '2 days')
GROUP BY 1 ORDER BY 1;
```

**합격선**: with_ai = total. ai_pass 이후 record는 모두 ai 키를 가진다.
candidate phase는 ai = null 이 정상.

## 합격 후

세 SQL 모두 합격선 충족 시 다음 단계:
1. 본 plan 문서 상단에 "**상태: 운영 검증 통과 (YYYY-MM-DD)**" 추가 commit.
2. P1 implementation plan 작성 (분석 스크립트). spec §5 참조.
```

- [ ] **Step 2: 커밋**

```bash
mkdir -p docs/runbooks
git add docs/runbooks/dante-scoring-p0-verification.md
git commit -m "docs(runbook): add P0 verification SQL for scan_detail.context"
```

- [ ] **Step 3: 사용자 게이트**

merge → 운영 → 1~2 거래일 후 위 SQL 실행 → 결과를 사용자에게 보고. 합격 시 P1 plan 작성으로 진행. 불합격 시 누락된 호출부를 찾아 수정 PR.

---

## 완료 정의 (Definition of Done)

- [ ] Task 1~8의 모든 step 체크
- [ ] `pytest tests/` 전체 통과 (회귀 없음)
- [ ] `ruff check app/ tests/` 통과
- [ ] `mypy app/worker/trading/strategy/ app/common/market/` 통과
- [ ] 운영 머지 후 1~2 거래일치 데이터로 SQL 1·2·3 모두 합격선 충족
- [ ] 본 plan 상단에 "운영 검증 통과" 표기 commit

## 주의 / Gotchas

- `scan_detail.context` 컬럼은 모델은 JSONB지만 DB 실제 타입은 `json`이라 `jsonb_pretty`/`->`를 직접 쓰면 에러. 검증 SQL은 `::jsonb` 캐스팅 후 사용 (예시에 반영). 마이그레이션은 별도 안 함.
- `record_scan_detail()`은 `context: dict | None` 파라미터를 이미 받음 (line 21). 새 파라미터 추가 PR 없음.
- AI advisor 결과 dataclass에 `breakout` 전용이 별도로 존재하면 Task 6에서 발견 즉시 serializer 분기 추가. 없으면 closing_price와 공유 (현 코드는 `ClosingPriceAssessment`를 breakout 분기에서도 재사용).
- `IndexSessionProvider`는 in-process 메모리 캐시 — 워커가 다중 프로세스로 실행되면 프로세스마다 1회씩 호출. 부담은 분당 ≤ 6회로 KIS rate limit과 무관한 수준.
- 시간 메타데이터는 UTC ISO 8601로 저장(`captured_at`)하되, KST 분 단위 표시(`session.trading_minute_kst`)는 분석 편의를 위해 별도. 백엔드 컨벤션 유지.

## 명시적으로 하지 않는 것 (YAGNI)

- 신 score 공식 / 신 게이트 — P3 plan에서 다룸.
- 분석 스크립트 / KIS 일봉 역산 — P1 plan에서 다룸.
- `signals` (JSONB) 컬럼 채우기 — `context` 하나로 충분, signals는 영구히 비워둠.
- score 항목 점수(volume_score 등) 분해 저장 — 현재는 raw 입력과 total_score만. P3에서 신 score 비교 시 필요하면 candidate dataclass 확장.
