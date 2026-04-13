# 전략 간 신호 통합 설계 (Signal Integration)

**날짜:** 2026-04-13
**상태:** 승인됨

---

## 1. 배경 및 문제

다중 전략 자동매매 시스템이 같은 종목을 여러 전략이 독립적으로 매수하여 다음 문제가 발생한다:

- **KIS 계좌는 종목 단위 단일 포지션**: 전략별 평단가(DB)와 실제 평단가(KIS)가 불일치
- **출구 규칙 충돌**: 한 전략이 익절, 다른 전략이 손절을 시도
- **집중 리스크**: 같은 종목에 여러 전략 자본이 합쳐져 배분 원칙 위반
- **거래세 낭비**: 동일 종목 중복 매도 시 0.18% 거래세 누적

**실제 사례 (4/9):**
```
15:20:29  pullback  065440 이루온 335주 매수 (score 92)
15:20:37  breakout  065440 이루온 335주 매수 (score 93)
```

## 2. 설계 결정 요약

| 항목 | 결정 | 근거 |
|------|------|------|
| 통합 범위 | 롱텀/숏텀 분리 | 스캘핑/데이트레이딩은 시간축이 달라 독립 운영이 자연스러움 |
| 통합 방식 | DB 기반 대표 선정 배치 | source of truth 유지, 경쟁 조건 없음 |
| 대표 선정 | 최고 점수 전략이 대표 (단일 매수) | 단순성, 프로 트레이더 정석 |
| 동점 처리 | 점수 > 자본 배분 > 스캔 시각 | 사용자 요구 |
| 소유권 | 대표 전략이 완전 소유 | 단순성, KIS 평단가와 일치 |
| 그룹 간 관계 | 독립 운영 | 복잡도 최소화 (Phase 2에서 재검토) |

## 3. 전체 아키텍처

### 3.1 세 가지 운영 모드

```
┌──────────────────────────────────────────────────────────────┐
│ 독립 그룹: scalping, daytrading                              │
│ - Disclosure 미사용, 기존 진입 로직 유지                     │
│ - 중복 매수 차단 안 함 (시간축 달라 자연스럽게 분리됨)       │
└──────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────┐
│ 통합 그룹 1: 당일 종가 매수                                  │
│ 전략: pullback, closing_price, breakout                     │
│                                                              │
│ 14:30~15:19  각 전략 스캔 → Disclosure 저장                 │
│ 15:19        EntryRepresentativeSelector 실행                │
│              → 종목별 대표 선정 → is_representative=true    │
│ 15:20~15:30  각 엔진 진입: is_representative=true만 매수    │
└──────────────────────────────────────────────────────────────┘

┌──────────────────────────────────────────────────────────────┐
│ 통합 그룹 2: 익일 스윙 매수                                  │
│ 전략: swing_rsi_momentum, swing                              │
│                                                              │
│ D-1 15:40~16:05  각 전략 스캔 → Disclosure 저장             │
│ D-1 16:10        EntryRepresentativeSelector 실행            │
│                  → 종목별 대표 선정                          │
│ D   09:10/09:45  각 엔진 진입: is_representative=true만 매수│
└──────────────────────────────────────────────────────────────┘
```

### 3.2 신규 / 변경 컴포넌트

| 구분 | 컴포넌트 | 역할 |
|------|---------|------|
| **신규** | `EntryRepresentativeSelector` | 그룹별 Disclosure 조회 → 대표 선정 → DB 마킹 |
| **신규** | `select_representatives()` | 순수 함수. 동점 처리 로직 |
| **변경** | `Disclosure` 모델 | `is_representative: bool` 컬럼 추가 |
| **변경** | `MultiStrategyEngine` | 15:19/16:10에 selector 실행 + catchup 로직 |
| **변경** | `pullback/closing_price/swing` 엔진 | 후보 조회 시 `is_representative=True` 필터 추가 |

## 4. 대표 선정 알고리즘

### 4.1 입력 데이터

```python
@dataclass
class CandidateEntry:
    stock_code: str
    strategy_type: str
    entry_score: float
    disclosure_id: str
    created_at: datetime
```

### 4.2 선정 로직 (순수 함수)

```python
def select_representatives(
    candidates: list[CandidateEntry],
    allocations: dict[str, float],
) -> list[str]:
    """종목별 최고 우선순위 후보의 disclosure_id만 반환."""
    by_stock: dict[str, CandidateEntry] = {}
    for c in candidates:
        best = by_stock.get(c.stock_code)
        if best is None or _is_better(c, best, allocations):
            by_stock[c.stock_code] = c
    return [c.disclosure_id for c in by_stock.values()]


def _is_better(
    a: CandidateEntry, b: CandidateEntry, allocations: dict[str, float]
) -> bool:
    # 1순위: entry_score
    if a.entry_score != b.entry_score:
        return a.entry_score > b.entry_score
    # 2순위: capital_allocation_pct
    a_alloc = allocations.get(a.strategy_type, 0.0)
    b_alloc = allocations.get(b.strategy_type, 0.0)
    if a_alloc != b_alloc:
        return a_alloc > b_alloc
    # 3순위: 스캔 시각 (빠른 것)
    return a.created_at < b.created_at
```

### 4.3 NULL 처리

- `entry_score` NULL → 0으로 정규화
- `created_at` NULL 가능성 없음 (DB `NOT NULL` + `func.now()`)

## 5. DB 스키마 변경

### 5.1 Disclosure 모델

```python
# backend/app/domains/disclosure/models.py
class Disclosure(Base):
    # ... 기존 필드 ...
    is_representative: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default="false", index=True
    )
```

### 5.2 Alembic 마이그레이션

```python
def upgrade():
    op.add_column(
        "disclosure",
        sa.Column(
            "is_representative",
            sa.Boolean(),
            nullable=False,
            server_default="false",
        ),
    )
    op.create_index(
        "ix_disclosure_is_representative",
        "disclosure",
        ["is_representative"],
    )

def downgrade():
    op.drop_index("ix_disclosure_is_representative", table_name="disclosure")
    op.drop_column("disclosure", "is_representative")
```

### 5.3 인덱스 근거

각 엔진의 진입 쿼리가 `WHERE is_representative = true AND ...` 필터링하므로 인덱스 필요.

### 5.4 기본값 안전성

- 기존 row: `is_representative=false` → 매수 안 됨 (과거 데이터이므로 영향 없음)
- 신규 row: `false` → 배치에서 `true`로 갱신
- **필수**: 마이그레이션, selector, 엔진 변경을 **같은 배포에 묶어서** 배포

## 6. EntryRepresentativeSelector

### 6.1 파일 위치

```
backend/app/worker/trading/entry_representative_selector.py  (신규)
```

### 6.2 클래스 설계

```python
GROUP_1 = frozenset({"pullback", "closing_price", "breakout"})
GROUP_2 = frozenset({"swing", "swing_rsi_momentum"})

_PREFIX_TO_STRATEGY = {
    "pullback": "pullback",
    "closing": "closing_price",
    "breakout": "breakout",
}


class EntryRepresentativeSelector:
    def __init__(self, db: AsyncSession, allocations: dict[str, float]):
        self._db = db
        self._allocations = allocations

    async def select_for_group(
        self, group: frozenset[str], today: str
    ) -> int:
        """그룹 내 대표 선정 → DB 마킹. 선정된 row 수 반환."""
        rows = await self._fetch_actionable(group, today)
        candidates = [self._to_candidate(r) for r in rows]
        representative_ids = select_representatives(candidates, self._allocations)
        if representative_ids:
            await self._mark_as_representative(representative_ids)
        return len(representative_ids)

    async def already_selected(
        self, group: frozenset[str], today: str
    ) -> bool:
        """해당 그룹의 오늘 배치가 이미 실행됐는지 확인."""
        count = await self._db.scalar(
            select(func.count()).select_from(Disclosure).where(
                Disclosure.rcept_dt == today,
                Disclosure.is_representative == True,
                or_(*[Disclosure.rcept_no.like(f"{s}_%") for s in group]),
            )
        )
        return (count or 0) > 0
```

### 6.3 전략 이름 추출

`Disclosure.rcept_no`는 `{prefix}_{stock_code}_{today}` 포맷이므로 prefix를 추출하여 전략 이름으로 역변환:
- `pullback_005930_20260413` → `pullback`
- `closing_005930_20260413` → `closing_price`
- `breakout_005930_20260413` → `breakout`
- swing: `rcept_no`가 DART 형식이므로 `report_nm`의 `[RSI모멘텀]` 태그 유무로 판단

### 6.4 Idempotency

- `select_for_group()`은 이미 `is_representative=True`인 row에 다시 `True`를 써도 무해 (UPDATE는 무변화)
- 재실행해도 같은 결과

## 7. 배치 실행 (MultiStrategyEngine 통합)

### 7.1 task 추가

`multi_engine.py`의 `_run_cycle()`에 태스크 추가:

```python
selector_task = asyncio.create_task(
    self._run_representative_selector(capital_manager),
    name="representative-selector",
)
# all_tasks에 포함
```

### 7.2 _run_representative_selector 로직

```python
async def _run_representative_selector(self, capital_manager):
    """15:19와 16:10에 그룹별 대표 선정 실행 + catchup."""
    selector = EntryRepresentativeSelector(
        db=self._selector_db,  # 전용 세션
        allocations=capital_manager._allocations,
    )

    # 1) 시작 시 catchup (놓친 배치 보정)
    await self._catchup_selection(selector)

    # 2) 주기 폴링
    last_group1_date = ""
    last_group2_date = ""
    while True:
        now = now_kst()
        today = now.strftime("%Y%m%d")
        hhmm = now.hour * 100 + now.minute

        if hhmm == 1519 and last_group1_date != today:
            if not await selector.already_selected(GROUP_1, today):
                count = await selector.select_for_group(GROUP_1, today)
                logger.info("대표 선정", group="group1", count=count)
            last_group1_date = today

        if hhmm == 1610 and last_group2_date != today:
            if not await selector.already_selected(GROUP_2, today):
                count = await selector.select_for_group(GROUP_2, today)
                logger.info("대표 선정", group="group2", count=count)
            last_group2_date = today

        await asyncio.sleep(30)
```

### 7.3 catchup 로직

엔진 재시작 시점이 배치 시각 이후이지만 진입 윈도우 내라면 즉시 실행:

```python
async def _catchup_selection(self, selector):
    now = now_kst()
    today = now.strftime("%Y%m%d")
    hhmm = now.hour * 100 + now.minute

    # 그룹1 catchup: 15:19 이후 ~ 15:30 이전
    if 1519 <= hhmm <= 1530:
        if not await selector.already_selected(GROUP_1, today):
            count = await selector.select_for_group(GROUP_1, today)
            logger.warning("catchup 그룹1 대표 선정", count=count)

    # 그룹2 catchup: 16:10 이후 ~ 다음날 09:45 이전
    # (익일 진입이므로 조건이 복잡: 오늘이냐 다음날이냐 판정 필요)
    # MVP에서는 당일 16:10~23:59 구간만 catchup, 익일 09:00 이전은 스킵
    if 1610 <= hhmm <= 2359:
        if not await selector.already_selected(GROUP_2, today):
            count = await selector.select_for_group(GROUP_2, today)
            logger.warning("catchup 그룹2 대표 선정", count=count)
```

## 8. 엔진 진입 로직 변경

### 8.1 공통 패턴

**기존:**
```python
select(Disclosure).where(
    Disclosure.rcept_no.like(f"pullback_%_{today_str}"),
    Disclosure.is_actionable == True,
    Disclosure.entered_at.is_(None),
)
```

**변경:**
```python
select(Disclosure).where(
    Disclosure.rcept_no.like(f"pullback_%_{today_str}"),
    Disclosure.is_actionable == True,
    Disclosure.is_representative == True,  # 추가
    Disclosure.entered_at.is_(None),
)
```

### 8.2 인메모리 후보 처리

`_scan_candidates()`가 메모리에 저장한 `self._candidates`는 **배치 선정 전**의 목록이므로, 진입 시점에 **항상 DB에서 재조회**한다:

```python
async def _closing_price_entry(self):
    # 메모리 우선 로직 제거, 항상 DB에서 대표 후보 조회
    self._candidates = await self._restore_representatives_from_db()
    if not self._candidates:
        logger.info("종가베팅: 매수 후보 없음 (대표 선정된 것 없음)", ...)
        return
    # ... 기존 매수 루프 유지
```

### 8.3 대상 파일

| 엔진 | 파일 | 메서드 |
|------|------|--------|
| pullback | `strategy/pullback/engine.py` | `_closing_price_entry`, `_restore_candidates_from_db` |
| closing_price / breakout | `strategy/closing_price/engine.py` | 동일 |
| swing (공시) | `strategy/swing/engine.py` | `_conditional_entry` 내 후보 조회 쿼리 |
| swing_rsi | `strategy/swing/engine.py` | `_rsi_momentum_entry` 내 후보 조회 쿼리 |

### 8.4 영향 없는 엔진

- scalping: Disclosure 미사용
- daytrading: Disclosure 미사용

## 9. 에러 처리

| 상황 | 처리 |
|------|------|
| 배치 실행 중 DB 오류 | 트랜잭션 rollback + ERROR 로그 + Telegram 알림 |
| 배치 실행 시각을 놓침 (재시작) | 엔진 시작 시 catchup + 주기 폴링 중 놓친 시각 체크 |
| entry_score NULL | `select_representatives()` 내부에서 0으로 정규화 |
| 그룹 간 동일 종목 | 독립 운영 (Phase 2에서 재검토) |
| 멀티 엔진 인스턴스 | 단일 Trading Engine 프로세스 구조로 충돌 없음 + `already_selected()` 가드 |
| 배치 실패로 매수 0건 | ERROR 로그 + Telegram 알림으로 운영자 인지 |

## 10. 테스트 전략

### 10.1 순수 함수 단위 테스트

`tests/unit/worker/trading/test_entry_representative_selector.py`

- `test_different_stocks_all_selected`
- `test_same_stock_highest_score_wins`
- `test_same_score_higher_allocation_wins`
- `test_same_score_same_allocation_earliest_wins`
- `test_null_score_treated_as_zero`
- `test_empty_candidates_returns_empty_list`

### 10.2 EntryRepresentativeSelector 통합 테스트

- `test_marks_representatives_in_db`
- `test_idempotent_on_repeated_execution`
- `test_already_selected_returns_true_after_marking`
- `test_empty_group_returns_zero`

### 10.3 엔진 진입 테스트

기존 `test_pullback_engine.py`, `test_closing_price_engine.py`, `test_swing_engine.py`에 케이스 추가:

- `test_entry_skips_non_representative_candidates`
- `test_entry_matches_only_representative`

### 10.4 엔드-투-엔드 테스트

`tests/integration/worker/trading/test_cross_strategy_dedup.py` (신규)

- `test_same_stock_different_strategies_single_buy`
- `test_catchup_runs_missed_selection`

## 11. 롤아웃 전략

### 11.1 배포 순서 (단일 배포)

1. 마이그레이션 (`is_representative` 컬럼 추가)
2. `EntryRepresentativeSelector` 구현 + 테스트
3. `MultiStrategyEngine`에 selector task 등록
4. 5개 엔진 진입 로직 변경
5. 통합 테스트
6. 단일 배포로 묶어서 반영

### 11.2 롤백

- DB 롤백: `is_representative` 컬럼 제거 (downgrade)
- 코드 롤백: 이전 커밋으로 revert

### 11.3 모니터링

- Telegram: 배치 실행 완료/실패 알림
- 로그: `count` 및 대표 선정된 종목 목록
- 검증: 다음 날 trade 테이블에서 동일 종목 중복 매수가 사라졌는지 확인
