# 수동 스캔 결과를 Disclosure에 등록 (옵션 A)

**날짜:** 2026-04-27
**범위:** `closing_price` (Dante Core), `breakout` (Dante 종가돌파추격), `pullback` (Dante 눌림목반등)
**목표:** 사용자가 UI에서 트리거한 수동 스캔 결과를 `Disclosure` 테이블에 등록하여,
엔진의 entry 흐름(`_closing_price_entry` / `_pullback_entry`)이 자동 스캔과 동일하게
후보를 픽업해 매수까지 진행되도록 한다.

---

## 1. 배경

### 1.1 관찰된 문제 (2026-04-27)

- 14:36 ~ 15:25 사이 trading-engine이 GitLab CI 재배포로 재시작됨.
- breakout 자동 스캔 시각(15:10~15:19)이 다운타임에 걸려 누락.
- 사용자가 15:26에 UI에서 수동 스캔 트리거 → backend가 4건 후보 정상 발견.
- 그러나 trade 테이블엔 오늘 breakout 매수 0건. **수동 스캔 결과가 매수로 이어지지 않음**.

### 1.2 원인

엔진의 entry 흐름은 `_restore_candidates_from_db()`로 `Disclosure` 테이블에서 후보를
읽는다:

- `closing_price/engine.py:979~993` — `Disclosure.rcept_no.like(f"{prefix}_%_{today_str}")` 조건.
- `pullback/engine.py:976~993` — 동일 패턴.

**자동 스캔(`_scan_candidates`)은 후보를 `Disclosure`에 저장**하지만
(`closing_price/engine.py:354~382`, `pullback/engine.py:380~408`),
**수동 스캔(`_run_closing_scan` / `_run_pullback_scan`)은 ScanResponse만 반환하고
`Disclosure` 저장을 안 한다**. 따라서 entry 흐름이 후보를 못 본다.

### 1.3 이미 적용된 fix (참고)

- `d4aae3a feat(scan): record manual scan results to scan_log/scan_detail` — 수동 스캔이
  scan_log/scan_detail에 기록되어 분석 페이지에 노출되게 함. 단 매수 트리거와는 무관.

이 plan은 그 다음 단계 (Disclosure 등록 → 매수 가능).

---

## 2. 자동 스캔의 Disclosure 등록 패턴 (참고 코드)

`closing_price/engine.py:354~382` (closing_price + breakout 공용):

```python
today_str = datetime.now(KST).strftime("%Y%m%d")
tag = "[돌파추격]" if self._strategy_type == "breakout" else "[종가베팅]"
prefix = "breakout" if self._strategy_type == "breakout" else "closing"
for c in self._candidates:
    normalized_score = int(clamp_score_100(c.score) or 0)
    await ensure_stock_registered(self._db, c.stock_code, c.stock_name)
    self._db.add(
        Disclosure(
            strategy_config_id=strategy_config_id,
            stock_code=c.stock_code,
            corp_name=c.stock_name,
            corp_cls="Y",
            report_nm=f"{tag} {c.detail[:60]}",
            rcept_no=f"{prefix}_{c.stock_code}_{today_str}",
            rcept_dt=today_str,
            ai_score=normalized_score,
            ai_sentiment="positive",
            ai_reasoning=c.detail[:500],
            event_type="other",
            entry_score=normalized_score,
            scan_price=c.current_price,
            is_actionable=True,
            trading_mode=self._trading_mode,
        )
    )
await self._db.commit()
```

`pullback/engine.py:380~408`도 거의 동일. 차이:
- `tag = "[눌림목반등]"`
- `prefix = "pullback"`

`Disclosure.rcept_no`가 PK 또는 unique이므로 같은 날 같은 종목 같은 전략이면 중복.
자동 스캔이 먼저 돌고 수동 스캔이 같은 후보를 또 발견하면 충돌 위험.

---

## 3. 변경 범위

### 3.1 대상 파일

`backend/app/domains/setting/routers.py`의 다음 3개 함수:

| 함수 | 전략 |
|---|---|
| `_run_closing_scan` | closing_price + breakout |
| `_run_pullback_scan` | pullback |

`_run_disclosure_scan` (swing) / `_run_rsi_scan` (swing_rsi_momentum)은 **이번 plan 범위 밖**.
두 전략의 매수 흐름은 disclosure_collector / RsiMomentumScanService가 별도로 진행하므로
수동 스캔과 매수의 연결 구조가 다르다. 추후 별도 plan에서 검토.

### 3.2 신규/수정

- 신규: `_register_manual_scan_disclosures()` 헬퍼 (이번 plan에서 추가)
- 수정: `_run_closing_scan`, `_run_pullback_scan` 두 함수 — 헬퍼 호출 추가

### 3.3 변경 안 함

- `_record_manual_scan` (이미 `d4aae3a`에 추가됨, scan_log/scan_detail 용)
- 엔진 코드 (자동 스캔, entry 흐름, restore) — 수정 불필요

---

## 4. Task 분해 (TDD)

### Task 1 — `_register_manual_scan_disclosures()` 헬퍼 추가

**파일:** `backend/app/domains/setting/routers.py`

**시그니처:**

```python
async def _register_manual_scan_disclosures(
    db: AsyncSession,
    strategy_type: str,
    candidates: list,
    trading_mode: str,
) -> int:
    """수동 스캔 결과를 Disclosure에 등록하여 entry 흐름이 픽업하게 한다.

    자동 스캔(engine._scan_candidates)의 Disclosure 저장 로직과 동일 구조.
    rcept_no가 자동 스캔과 같은 prefix를 사용해 entry 흐름의 like 패턴에 매칭되도록.

    중복 방지: 같은 날 같은 종목이 자동 스캔으로 이미 등록되어 있으면 skip.
    UPSERT 대신 사전 SELECT로 처리 (단순성, 트랜잭션 충돌 회피).

    Returns:
        실제 등록된 후보 수.
    """
```

**구현 골격:**

```python
from datetime import datetime
from sqlalchemy import select

from app.common.market.timezone import KST
from app.common.stock.resolver import ensure_stock_registered
from app.domains.disclosure.models import Disclosure
from app.domains.disclosure.score_utils import clamp_score_100
from app.domains.setting.repositories import SettingRepository


_PREFIX_BY_STRATEGY = {
    "closing_price": "closing",
    "breakout": "breakout",
    "pullback": "pullback",
}
_TAG_BY_STRATEGY = {
    "closing_price": "[종가베팅]",
    "breakout": "[돌파추격]",
    "pullback": "[눌림목반등]",
}


async def _register_manual_scan_disclosures(
    db: AsyncSession,
    strategy_type: str,
    candidates: list,
    trading_mode: str,
) -> int:
    if not candidates or strategy_type not in _PREFIX_BY_STRATEGY:
        return 0

    prefix = _PREFIX_BY_STRATEGY[strategy_type]
    tag = _TAG_BY_STRATEGY[strategy_type]
    today_str = datetime.now(KST).strftime("%Y%m%d")
    strategy_config_id = await SettingRepository(db).find_config_id_by_strategy_type(strategy_type)

    # 사전 중복 체크: 같은 날 같은 prefix로 이미 등록된 종목 셋
    existing = await db.execute(
        select(Disclosure.stock_code).where(
            Disclosure.rcept_no.like(f"{prefix}_%_{today_str}"),
            Disclosure.trading_mode == trading_mode,
        )
    )
    already = {row[0] for row in existing.all()}

    registered = 0
    for c in candidates:
        if c.stock_code in already:
            continue
        normalized_score = int(clamp_score_100(c.score) or 0)
        await ensure_stock_registered(db, c.stock_code, c.stock_name)
        db.add(
            Disclosure(
                strategy_config_id=strategy_config_id,
                stock_code=c.stock_code,
                corp_name=c.stock_name,
                corp_cls="Y",
                report_nm=f"{tag} {c.detail[:60]}",
                rcept_no=f"{prefix}_{c.stock_code}_{today_str}",
                rcept_dt=today_str,
                ai_score=normalized_score,
                ai_sentiment="positive",
                ai_reasoning=c.detail[:500],
                event_type="other",
                entry_score=normalized_score,
                scan_price=c.current_price,
                is_actionable=True,
                trading_mode=trading_mode,
            )
        )
        registered += 1
    await db.commit()
    return registered
```

**TDD 단위 테스트:** `backend/tests/domains/setting/test_manual_scan_disclosures.py`

테스트 케이스 (in-memory SQLite or 기존 conftest fixture 사용):
1. `test_register_manual_scan_disclosures_inserts_rows` — closing_price 후보 2건 등록, Disclosure 행 2개 생성, rcept_no가 `closing_{code}_{today}` 형식.
2. `test_register_manual_scan_disclosures_skips_duplicates` — 같은 날 같은 종목이 이미 등록되어 있으면 skip, 신규 1건만 추가.
3. `test_register_manual_scan_disclosures_unsupported_strategy_returns_zero` — `swing` 등 미지원 전략은 0 반환.
4. `test_register_manual_scan_disclosures_uses_correct_prefix_per_strategy` — closing_price/breakout/pullback이 각자 다른 prefix.
5. `test_register_manual_scan_disclosures_empty_candidates_returns_zero`.

기존 swing 도메인 테스트 패턴 참고: `backend/tests/domains/swing/` 또는 `backend/tests/domains/disclosure/`.

### Task 2 — `_run_closing_scan` / `_run_pullback_scan` 호출부 추가

`scanner.scan_with_diagnostics()` 직후, `_record_manual_scan()` 호출 직전 또는 직후에
`await _register_manual_scan_disclosures(db, strategy_type, candidates, trading_mode)` 추가.

순서 권장: `_record_manual_scan` (scan_log) → `_register_manual_scan_disclosures` (Disclosure).
실패 시 scan_log는 남고 Disclosure만 누락되는 게 운영 모니터링상 더 좋다.

### Task 3 — 통합 검증 (수동 시나리오)

배포 후 다음 거래일에:

1. 자동 스캔 시각(예: breakout 15:10) 전에 trading-engine을 재시작해 자동 스캔을 일부러 누락시키기 어려우므로, 시뮬레이션 대신 일반 거래일에 수동 스캔 트리거.
2. 수동 스캔 종료 후:
   - 분석 페이지에 `(수동) ...` 카드 보임 (이미 `d4aae3a`에서 작동).
   - **`Disclosure` 테이블에 `rcept_no LIKE '{prefix}_%_{today}'` 행 추가됨**.
3. 수동 스캔이 entry 윈도우(15:20~15:30 등) 안에 끝나면 자동 매수 발생 검증.
4. entry 윈도우 후에 수동 스캔 끝나도 다음 날 morning_exit 흐름은 무관.

---

## 5. 검증 SQL

배포 후 운영 검증:

```sql
-- 수동 스캔 직후 Disclosure 등록 여부
SELECT strategy_config_id, stock_code, corp_name, rcept_no, scan_price, ai_score, created_at
FROM disclosures
WHERE rcept_no LIKE 'breakout_%_2026MMDD'
  AND trading_mode = 'mock'
ORDER BY created_at DESC
LIMIT 10;

-- 매수까지 이어졌는지
SELECT t.stock_code, t.price, t.quantity, t.trade_reason, t.executed_at
FROM trade t
WHERE t.strategy_type = 'breakout'
  AND t.side = 'buy'
  AND t.created_at >= '2026-MM-DD'
ORDER BY t.executed_at DESC;
```

---

## 6. 리스크 / 주의사항

| 리스크 | 완화 |
|---|---|
| 자동 스캔 직후 사용자가 수동 스캔 트리거 → 같은 종목 중복 등록 | 사전 SELECT로 같은 날 같은 prefix 종목 skip |
| 수동 스캔이 entry 윈도우(15:20~15:30) 끝난 후 완료되어 그 날은 매수 못 함 | 의도된 동작. UI에서 "매수 윈도우 N분 남음" 표시는 별도 작업 |
| `Disclosure.scan_price`가 수동 스캔 시점 가격이라 자동 스캔(15:10~15:19)과 다름 | scan_price는 entry 흐름의 표시용일 뿐 매수가에 직접 사용 안 됨. 영향 작음 |
| swing/swing_rsi_momentum이 같은 패턴 적용 안 됨 | 두 전략의 매수 흐름이 다른 구조라 별도 plan 필요. 이번 범위 밖 명시 |
| `db.commit()` 두 번 호출 (`_record_manual_scan` + `_register_manual_scan_disclosures`) | 순서가 분리되어도 트랜잭션 안전. record_manual_scan 실패 시 disclosure 등록 시도 안 함 (예외 전파) |

---

## 7. 산출물

- 신규: `_register_manual_scan_disclosures()` in `backend/app/domains/setting/routers.py`
- 수정: `_run_closing_scan`, `_run_pullback_scan` 호출부 추가
- 테스트: `backend/tests/domains/setting/test_manual_scan_disclosures.py` (5건)
- commit message:
  ```
  feat(scan): manual scan registers candidates to Disclosure for entry pickup

  수동 스캔 결과를 자동 스캔과 동일하게 Disclosure에 저장하여 entry 흐름이
  픽업할 수 있도록. closing_price / breakout / pullback 적용. 같은 날 동일 종목
  중복 등록은 사전 SELECT로 skip.

  swing / swing_rsi_momentum은 매수 흐름이 다른 구조라 별도 plan에서 처리.
  ```
- 검증: pytest + ruff clean, 그 후 main으로 merge + push (사용자 명시 시).

---

## 8. 작업 명령 (다음 컨텍스트에서)

새 Claude 세션에서 다음 메시지 입력:

> `docs/plans/2026-04-27-manual-scan-disclosure-registration.md`을 읽고 그대로 작업해줘.
> Task 1·2·3 모두 진행. 테스트 통과 후 git commit + main merge + push까지.
> 옵션 A 그대로 — closing_price / breakout / pullback 3개 전략만 적용. swing 계열은 범위 밖.
