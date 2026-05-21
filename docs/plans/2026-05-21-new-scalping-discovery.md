# new-scalping 발굴/카운터팩추얼 분석 도구 (sub-project B) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** scalping 진입 임계값(호가 imbalance / 구간 range_position)을 사후 데이터로 스윕해 "이 임계값으로 바꿨다면 손익이 어떻게 됐을지"를 청산룰 시뮬 P&L로 정량화하는 오프라인 분석 도구 + loosen 분석용 near-miss 계측을 만든다.

**Architecture:** (1) `tick_evaluator.evaluate()`가 near-miss 틱의 피처를 반환하도록 하고 엔진이 `signal_shadow` phase로 `scan_detail`에 기록(throttle+floor). (2) 기존 `strategy-tuning-analysis` 스킬에 번들 스크립트 `counterfactual_scalping.py` 추가 — scan_detail 피처+forward price를 끌어와 신호별 청산룰 시뮬 P&L 계산, 임계값 단변량 스윕 + imbalance×range pairwise 리포트.

**Tech Stack:** Python 3.13, SQLAlchemy async, pytest. 분석 스크립트는 운영 `auto-stock-api` 컨테이너에서 실행.

설계 출처: `docs/specs/2026-05-21-new-scalping-discovery-design.md`

---

## File Structure

- `backend/app/worker/trading/strategy/scalping/tick_evaluator.py` (수정) — near-miss 시 `details` 반환. evaluate() 반환을 `(SignalEvent|None, reason, details|None)` 3-튜플로 확장.
- `backend/app/worker/trading/strategy/scalping/engine.py` (수정) — evaluate() 호출부 언팩 + near-miss를 `signal_shadow`로 기록(floor/throttle 재사용).
- `backend/app/worker/trading/strategy/scalping/tick_evaluator.py` 상수 추가 — `SHADOW_FLOOR=1.0`, `SHADOW_RANGE_CEIL=0.6`.
- `.claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py` (신규) — 분석 스크립트.
- `.claude/skills/strategy-tuning-analysis/SKILL.md` (수정) — 카운터팩추얼 워크플로 추가.
- `backend/tests/worker/trading/strategy/scalping/test_tick_evaluator_shadow.py` (신규) — near-miss 반환 테스트.
- `backend/tests/skills/test_counterfactual_scalping.py` (신규) — 시뮬 P&L + 스윕 순수로직 테스트. (tests 미러가 아니지만 스킬 스크립트라 별도 위치; 대안: 스크립트 내부 `if __name__` 자가검증. 아래 Task 2/3에서 pytest 임포트 경로 명시.)

> **참고**: 분석 스크립트의 DB 조회·리포트 출력 글루는 기존 `analyze_strategy_pnl.py` 패턴(엔진 생성, FIFO 재사용, 운영 컨테이너 실행)을 따른다. 순수 계산 로직(시뮬 P&L, 스윕 집계)만 단위 테스트한다.

---

## Task 1: tick_evaluator near-miss 피처 반환

**Files:**
- Modify: `backend/app/worker/trading/strategy/scalping/tick_evaluator.py` (상수 추가 + 874/877행 near-miss return에 details 추가, 891행 approved return에도 details 유지)
- Test: `backend/tests/worker/trading/strategy/scalping/test_tick_evaluator_shadow.py`

현재 `evaluate()`는 `(SignalEvent|None, reason)` 2-튜플 반환. near-miss(`return None, "no_range_bottom(...)"` 874행, `return None, "no_confirm_signal(...)"` 877행)에서도 `details`는 이미 빌드돼 있다. 이를 3-튜플 `(event, reason, details)`로 확장한다.

- [ ] **Step 1: 기존 evaluate 호출부·반환부 전수 확인**

Run: `grep -rn "\.evaluate(" backend/app/worker/trading/strategy/scalping/ backend/tests/`
목적: 2-튜플 언팩하는 모든 호출부를 식별(엔진 + 기존 테스트). 3-튜플로 바꾸면 전부 갱신 필요.

- [ ] **Step 2: 실패 테스트 작성 (near-miss가 details 반환)**

`backend/tests/worker/trading/strategy/scalping/test_tick_evaluator_shadow.py`:

```python
"""near-miss 틱이 details를 반환해 shadow 기록이 가능한지 검증."""
import pytest
from app.worker.trading.strategy.scalping.tick_evaluator import TickEvaluator


def _feed_range_bottom_but_low_imbalance(ev: TickEvaluator, code: str) -> None:
    """range_bottom은 만족하나 imbalance가 임계값(1.3) 미만인 틱을 구성한다.
    실제 구성은 evaluator의 tick/orderbook 주입 API에 맞춘다 (Step 1에서 확인한 시그니처 사용).
    """
    # 구현 시: ev.on_tick(...) / ev.on_orderbook(...) 로 imbalance≈1.1, range_position≈0.3 상태를 만든다.
    raise NotImplementedError  # Step 4에서 실제 주입 코드로 교체


@pytest.mark.skip(reason="evaluator 주입 API 확인 후 Step 4에서 활성화")
def test_near_miss_returns_details_with_imbalance():
    ev = TickEvaluator(...)  # Step 4에서 실제 생성자 인자 채움
    _feed_range_bottom_but_low_imbalance(ev, "005930")
    event, reason, details = ev.evaluate("005930", current_price=10000)
    assert event is None
    assert "no_confirm_signal" in reason or "no_range_bottom" in reason
    assert details is not None
    assert "imbalance_ratio" in details or "range_position" in details
```

> **주**: evaluator의 틱/호가 주입 시그니처는 Step 1 grep으로 확인한 기존 테스트(`test_tick_evaluator*.py`)의 셋업을 그대로 차용한다. 셋업이 복잡하면 기존 테스트 픽스처를 재사용.

- [ ] **Step 3: 반환 시그니처 3-튜플로 확장 (구현)**

`tick_evaluator.py` 상단 상수 영역에 추가:
```python
SHADOW_FLOOR = 1.0          # near-miss 기록 imbalance 하한
SHADOW_RANGE_CEIL = 0.6     # near-miss 기록 range_position 상한
```

`evaluate()` 내 모든 `return None, "..."` 를 `return None, "...", details` 로 바꾸고, 마지막 approved 반환도 `return SignalEvent(...), "approved", details` 로 바꾼다. `details`가 아직 안 만들어진 초기 return(orderbook 없음 등)은 `return None, "...", None`.

- [ ] **Step 4: 모든 호출부를 3-튜플 언팩으로 갱신**

엔진(`engine.py`)과 기존 테스트의 `event, reason = ev.evaluate(...)` → `event, reason, details = ev.evaluate(...)` (또는 `event, reason, _ = ...`). Step 1 grep 결과의 모든 위치. 그리고 Step 2 테스트의 `@pytest.mark.skip` 제거 + 실제 주입 코드 작성.

- [ ] **Step 5: 테스트 실행**

Run: `cd backend && pytest tests/worker/trading/strategy/scalping/ -q`
Expected: 전체 PASS (기존 + 신규 shadow 테스트).

- [ ] **Step 6: 커밋**

```bash
git add backend/app/worker/trading/strategy/scalping/tick_evaluator.py backend/tests/worker/trading/strategy/scalping/test_tick_evaluator_shadow.py backend/app/worker/trading/strategy/scalping/engine.py
git commit -m "feat(scalping): evaluate() returns near-miss details for shadow capture"
```

---

## Task 2: engine에서 signal_shadow 기록

**Files:**
- Modify: `backend/app/worker/trading/strategy/scalping/engine.py` (evaluate 호출부 직후, 기존 `_tick_reject_cache` throttle 블록 내 `event is None` 분기)
- Test: `backend/tests/worker/trading/strategy/scalping/test_shadow_recording.py`

engine.py의 기존 reject 기록 분기(대략 1287~1314행)는 `event is not None`이면 `signal`, 아니면 `entry_rejected`를 기록한다. near-miss(`event is None` + `details` 존재 + floor 충족)일 때 `entry_rejected` 대신 `signal_shadow`를 기록하도록 분기 추가.

- [ ] **Step 1: 실패 테스트 작성 (near-miss → signal_shadow 기록, floor 미만 → 미기록)**

`backend/tests/worker/trading/strategy/scalping/test_shadow_recording.py`:

```python
"""near-miss 틱이 signal_shadow로 기록되는지, floor 미만은 무시되는지 검증."""
from app.worker.trading.strategy.scalping.tick_evaluator import (
    SHADOW_FLOOR, SHADOW_RANGE_CEIL,
)


def _is_near_miss(details: dict) -> bool:
    """엔진이 shadow 기록 여부를 결정하는 게이트 (구현과 동일 로직)."""
    if not details:
        return False
    imb = details.get("imbalance_ratio")
    pos = details.get("range_position")
    return (imb is not None and imb >= SHADOW_FLOOR) or (pos is not None and pos <= SHADOW_RANGE_CEIL)


def test_near_miss_band_is_recordable():
    assert _is_near_miss({"imbalance_ratio": 1.1, "range_position": 0.8}) is True   # imb floor
    assert _is_near_miss({"imbalance_ratio": 0.9, "range_position": 0.3}) is True   # range ceil
    assert _is_near_miss({"imbalance_ratio": 0.9, "range_position": 0.9}) is False  # 둘 다 밖
    assert _is_near_miss({}) is False
```

> **주**: 엔진 전체 경로(WebSocket/DB)는 단위 테스트가 무거우므로, shadow 기록 게이트 로직을 `_is_near_miss(details)` 헬퍼 함수로 추출해 순수 테스트한다. 엔진은 이 헬퍼를 호출한다.

- [ ] **Step 2: 테스트 실행 (실패 확인)**

Run: `cd backend && pytest tests/worker/trading/strategy/scalping/test_shadow_recording.py -q`
Expected: FAIL (`_is_near_miss` import 불가 — 아직 미구현).

- [ ] **Step 3: 헬퍼 + 기록 분기 구현**

`tick_evaluator.py`(상수 옆) 또는 engine 모듈에 헬퍼 추가:
```python
def is_near_miss(details: dict | None) -> bool:
    if not details:
        return False
    imb = details.get("imbalance_ratio")
    pos = details.get("range_position")
    return (imb is not None and imb >= SHADOW_FLOOR) or (pos is not None and pos <= SHADOW_RANGE_CEIL)
```

engine.py 기록 분기 수정 (기존 `event is None` → `entry_rejected` 자리):
```python
else:
    if is_near_miss(details):
        await record_scan_detail(
            self._db, scan_log_id=scan_log.id, stock_code=stock_code, stock_name="",
            phase="signal_shadow", block_reason=reason, price_at_event=current_price,
            strategy_type=self._strategy_type, trading_mode=self._trading_mode,
            pipeline_id=pipe_id, context=dict(details) if details else None,
        )
    else:
        await record_scan_detail(  # 기존 entry_rejected 유지
            self._db, scan_log_id=scan_log.id, stock_code=stock_code, stock_name="",
            phase="entry_rejected", block_reason=reason, price_at_event=current_price,
            strategy_type=self._strategy_type, trading_mode=self._trading_mode, pipeline_id=pipe_id,
        )
```
(기존 `_tick_reject_cache` 30초 throttle 블록 안에 그대로 두어 볼륨 통제 유지. `details`는 Task 1에서 언팩됨.)

테스트 파일의 `_is_near_miss` 대신 실제 `is_near_miss`를 import하도록 수정.

- [ ] **Step 4: 테스트 실행 (통과)**

Run: `cd backend && pytest tests/worker/trading/strategy/scalping/ -q`
Expected: PASS.

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/strategy/scalping/engine.py backend/app/worker/trading/strategy/scalping/tick_evaluator.py backend/tests/worker/trading/strategy/scalping/test_shadow_recording.py
git commit -m "feat(scalping): record near-miss ticks as signal_shadow for loosen analysis"
```

---

## Task 3: 청산룰 시뮬 P&L 함수 (순수)

**Files:**
- Create: `.claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py` (함수 `simulate_exit_pnl` 먼저)
- Test: `.claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_scalping.py` (스크립트 옆 — pytest로 직접 실행)

신호별 forward path에 청산룰을 재생해 추정 실현손익률(수수료 전 단순 비율)을 산출. 청산 파라미터(실측, `tick_exit_rules.py`):
- 신호별 `(timeout_sec, tp_pct, sl_pct)`: orderbook_imbalance (210, +0.012, -0.006), range_bottom_entry (270, +0.018, -0.009), strength_surge (180, +0.012, -0.006), tick_impulse (240, +0.012, -0.006), volume_spike (270, +0.020, -0.010), default (180, +0.012, -0.006).
- be_plus: 90초 경과 + 수익률 ≥ +0.008 이면 즉시 익절.
- forward point 시각: +60s, +120s, +180s.

- [ ] **Step 1: 실패 테스트 작성**

`.claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_scalping.py`:

```python
import importlib.util, pathlib
spec = importlib.util.spec_from_file_location(
    "cf", pathlib.Path(__file__).with_name("counterfactual_scalping.py"))
cf = importlib.util.module_from_spec(spec); spec.loader.exec_module(cf)


def test_stop_loss_hit_at_60s():
    # range_bottom_entry sl=-0.9%. +60s에 -1.0% → sl 청산 -0.009.
    r = cf.simulate_exit_pnl("range_bottom_entry", 10000, {60: 9900, 120: 9950, 180: 10100})
    assert r["exit_reason"] == "stop_loss"
    assert round(r["pnl_pct"], 4) == -0.009

def test_take_profit_hit():
    # tp=+1.8%. +120s에 +2.0% → tp 청산 +0.018.
    r = cf.simulate_exit_pnl("range_bottom_entry", 10000, {60: 10050, 120: 10200, 180: 10100})
    assert r["exit_reason"] == "take_profit"
    assert round(r["pnl_pct"], 4) == 0.018

def test_be_plus_exit():
    # be_plus: 90s 경과(=120s) + ≥+0.8%. +120s에 +1.0% (tp 미달) → be_plus 청산 = 실제수익률.
    r = cf.simulate_exit_pnl("range_bottom_entry", 10000, {60: 10030, 120: 10100, 180: 10050})
    assert r["exit_reason"] == "be_plus"
    assert round(r["pnl_pct"], 4) == 0.010

def test_timeout_flat():
    # 어디에도 안 걸리고 마지막 포인트(180s)에서 timeout 청산.
    r = cf.simulate_exit_pnl("range_bottom_entry", 10000, {60: 10010, 120: 10020, 180: 10030})
    assert r["exit_reason"] == "timeout"
    assert round(r["pnl_pct"], 4) == 0.003
```

- [ ] **Step 2: 실행 (실패 확인)**

Run: `cd .claude/skills/strategy-tuning-analysis/scripts && python -m pytest test_counterfactual_scalping.py -q`
Expected: FAIL (모듈/함수 없음).

- [ ] **Step 3: simulate_exit_pnl 구현**

`counterfactual_scalping.py`:
```python
EXIT_PARAMS = {
    "orderbook_imbalance": (210, 0.012, -0.006),
    "range_bottom_entry": (270, 0.018, -0.009),
    "strength_surge": (180, 0.012, -0.006),
    "tick_impulse": (240, 0.012, -0.006),
    "volume_spike": (270, 0.020, -0.010),
}
_DEFAULT = (180, 0.012, -0.006)
BE_PLUS_SEC = 90.0
BE_PLUS_PCT = 0.008


def simulate_exit_pnl(primary_signal: str, entry_price: int, fwd: dict[int, int | None]) -> dict:
    """forward path에 청산룰 재생 → {pnl_pct, exit_reason}. fwd: {60: price|None, 120:..., 180:...}."""
    timeout_sec, tp_pct, sl_pct = EXIT_PARAMS.get(primary_signal, _DEFAULT)
    last_pct, last_sec = 0.0, 0
    for sec in (60, 120, 180):
        price = fwd.get(sec)
        if price is None or entry_price <= 0:
            continue
        pct = (price - entry_price) / entry_price
        last_pct, last_sec = pct, sec
        if pct <= sl_pct:
            return {"pnl_pct": sl_pct, "exit_reason": "stop_loss", "exit_sec": sec}
        if pct >= tp_pct:
            return {"pnl_pct": tp_pct, "exit_reason": "take_profit", "exit_sec": sec}
        if sec >= BE_PLUS_SEC and pct >= BE_PLUS_PCT:
            return {"pnl_pct": pct, "exit_reason": "be_plus", "exit_sec": sec}
        if sec >= timeout_sec:
            return {"pnl_pct": pct, "exit_reason": "timeout", "exit_sec": sec}
    return {"pnl_pct": last_pct, "exit_reason": "timeout", "exit_sec": last_sec}
```

- [ ] **Step 4: 실행 (통과)**

Run: `cd .claude/skills/strategy-tuning-analysis/scripts && python -m pytest test_counterfactual_scalping.py -q`
Expected: 4 passed.

- [ ] **Step 5: 커밋**

```bash
git add .claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py .claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_scalping.py
git commit -m "feat(skills): add simulate_exit_pnl for counterfactual labeling"
```

---

## Task 4: 임계값 스윕 집계 (순수)

**Files:**
- Modify: `.claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py` (함수 `sweep_threshold`)
- Test: `.claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_scalping.py` (추가)

라벨된 신호 리스트에서 한 피처의 임계값을 스윕하며 "임계값 이상만 남겼을 때" 모집단의 건수/승률/시뮬 P&L 합을 계산.

- [ ] **Step 1: 실패 테스트 추가**

```python
def test_sweep_threshold_tighten():
    # signals: (feature_value, pnl_pct)
    signals = [
        {"feat": 1.1, "pnl_pct": -0.009},
        {"feat": 1.4, "pnl_pct": 0.018},
        {"feat": 1.6, "pnl_pct": 0.012},
        {"feat": 2.0, "pnl_pct": -0.006},
    ]
    rows = cf.sweep_threshold(signals, feature="feat", candidates=[1.0, 1.3, 1.5])
    # threshold 1.5: feat>=1.5 → [1.6:+0.012, 2.0:-0.006] = 2건, 합 +0.006, 승률 50%
    r15 = next(r for r in rows if r["threshold"] == 1.5)
    assert r15["kept"] == 2
    assert round(r15["pnl_sum"], 4) == 0.006
    assert round(r15["win_rate"], 2) == 0.5
```

- [ ] **Step 2: 실행 (실패 확인)**

Run: `cd .claude/skills/strategy-tuning-analysis/scripts && python -m pytest test_counterfactual_scalping.py::test_sweep_threshold_tighten -q`
Expected: FAIL.

- [ ] **Step 3: sweep_threshold 구현**

```python
def sweep_threshold(signals: list[dict], feature: str, candidates: list[float]) -> list[dict]:
    """각 후보 임계값에 대해 feature>=threshold인 신호만 남겼을 때의 집계."""
    out = []
    for th in candidates:
        kept = [s for s in signals if s.get(feature) is not None and s[feature] >= th]
        n = len(kept)
        win = sum(1 for s in kept if s["pnl_pct"] > 0)
        out.append({
            "threshold": th, "kept": n,
            "win_rate": win / n if n else 0.0,
            "pnl_sum": sum(s["pnl_pct"] for s in kept),
        })
    return out
```

- [ ] **Step 4: 실행 (통과)**

Run: `cd .claude/skills/strategy-tuning-analysis/scripts && python -m pytest test_counterfactual_scalping.py -q`
Expected: 5 passed.

- [ ] **Step 5: 커밋**

```bash
git add .claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py .claude/skills/strategy-tuning-analysis/scripts/test_counterfactual_scalping.py
git commit -m "feat(skills): add threshold sweep aggregation"
```

---

## Task 5: DB 글루 + 리포트 main + pairwise

**Files:**
- Modify: `.claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py` (main + DB 조회 + pairwise + 출력)

기존 `analyze_strategy_pnl.py`의 DB 연결 패턴(async engine, `DATABASE_URL`/`POSTGRES_PASSWORD`)을 그대로 차용.

- [ ] **Step 1: DB 조회 + 라벨 모집단 구성 작성**

scan_detail에서 `strategy_type='scalping'`, `phase IN ('signal','entry','signal_shadow')`, `context IS NOT NULL`, `price_at_event IS NOT NULL`, `price_after_1m/2m/3m 중 ≥1 NOT NULL` 조회. 각 행 → `{feat..., primary_signal(signals[0] 추정), pnl_pct(simulate_exit_pnl), phase}`. primary_signal은 `signals` 리스트에서 imbalance/range/impulse 우선순위로 결정(없으면 context로 추정 불가 시 default).

- [ ] **Step 2: 단변량 스윕 + pairwise + 리포트 출력**

각 피처(imbalance_ratio, range_position, range_width_pct, exec_strength, change_pct, recent_60s_pct)에 `sweep_threshold` 적용. imbalance×range_position 2D 버킷 그리드(셀별 건수/승률/pnl_sum). 출력: 모집단 N + 라벨 커버리지, 현 임계값 베이스라인(imbalance≥1.3 & range≤0.4), 피처별 스윕표(pnl_sum 최대 지점 표시), pairwise 그리드, mock/real 분리. `analyze_strategy_pnl.py`의 print 양식 차용.

- [ ] **Step 3: 운영 검증 실행**

```bash
scp -i /tmp/oracle_key .claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py ubuntu@168.107.33.107:/tmp/cf.py
ssh -i /tmp/oracle_key ubuntu@168.107.33.107 "docker cp /tmp/cf.py auto-stock-api:/app/cf.py && docker exec -w /app auto-stock-api python cf.py 2>&1 | head -60; docker exec auto-stock-api rm -f /app/cf.py; rm -f /tmp/cf.py"
```
Expected: 에러 없이 모집단 N·베이스라인·스윕표 출력. (배포 직후엔 signal_shadow 0건 — tighten 섹션만 의미, loosen은 데이터 축적 후.)

- [ ] **Step 4: 커밋**

```bash
git add .claude/skills/strategy-tuning-analysis/scripts/counterfactual_scalping.py
git commit -m "feat(skills): counterfactual_scalping main (DB glue + sweep report + pairwise)"
```

---

## Task 6: SKILL.md 카운터팩추얼 워크플로 추가

**Files:**
- Modify: `.claude/skills/strategy-tuning-analysis/SKILL.md`

- [ ] **Step 1: 데이터 수집 섹션에 counterfactual_scalping.py 추가**

"데이터 수집" 아래에 한 단락: scalping 임계값 튜닝 시 `counterfactual_scalping.py`를 운영 컨테이너에서 실행 → tighten은 즉시, loosen은 signal_shadow 축적(수 주) 후. 출력(베이스라인/스윕/pairwise)을 strategy-tuning.md 4번(튜닝 조정점 제안)의 근거로 사용. 한계(라벨 커버리지·intrabar 근사) 명시.

- [ ] **Step 2: 커밋**

```bash
git add .claude/skills/strategy-tuning-analysis/SKILL.md
git commit -m "docs(skills): document counterfactual workflow in strategy-tuning-analysis"
```

---

## Self-Review 결과 (작성자 점검)

- **Spec 커버리지**: 컴포넌트1(shadow 캡처)=Task 1-2, 컴포넌트2(분석 스크립트: 라벨=Task 3, 스윕=Task 4, DB글루+pairwise+출력=Task 5), SKILL.md=Task 6, 테스트 3종=Task 1·2·3·4. 한계는 spec·SKILL.md에 문서화. ✅
- **Placeholder**: Task 1 Step 2의 evaluator 주입은 기존 테스트 픽스처 차용으로 명시(셋업이 코드베이스 의존이라 grep 후 확정). 그 외 코드 블록은 실제 구현. 
- **타입 일관성**: `simulate_exit_pnl(primary_signal, entry_price, fwd)→{pnl_pct,exit_reason,exit_sec}`, `sweep_threshold(signals, feature, candidates)→[{threshold,kept,win_rate,pnl_sum}]`, `is_near_miss(details)→bool`, 상수 `SHADOW_FLOOR/SHADOW_RANGE_CEIL` Task 1·2 일치. ✅
- **범위**: B만. C(new-scalping 구현)·자동리포트·다변량은 명시적 제외. ✅
