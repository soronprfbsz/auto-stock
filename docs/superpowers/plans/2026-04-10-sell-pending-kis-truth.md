# 매도 체결 시 holding 직접 변경 제거 — KIS sync 위임

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 매도 "filled" 시 holding을 직접 수정하지 않고, KIS sync(60초)가 실제 잔고 기반으로 holding을 갱신하도록 변경

**Architecture:** 각 엔진에 `_sell_pending: dict[str, float]` (stock_code → monotonic timestamp)를 추가. 매도 "filled" 시 holding 대신 이 dict에 기록하여 중복 매도를 방지하고, KIS sync 주기(120초) 후 자동 만료하여 재평가 허용. `exit_manager.clear()`도 제거하여 exit 상태를 보존.

**Tech Stack:** Python, asyncio, SQLAlchemy async, pytest

---

### Task 1: 스캘핑 엔진 — `_sell_pending` 도입 및 `_execute_exit` 수정

**Files:**
- Modify: `backend/app/worker/trading/strategy/scalping/engine.py`

- [ ] **Step 1: `_sell_pending` dict 초기화 추가**

`__init__`에서 `_exit_in_progress` 선언 바로 아래에 추가:

```python
        self._sell_pending: dict[str, float] = {}  # stock_code → monotonic timestamp
```

- [ ] **Step 2: sell pending 체크/등록/만료 헬퍼 메서드 추가**

`_end_exit_processing` 메서드 바로 아래에 추가:

```python
    def _is_sell_pending(self, stock_code: str) -> bool:
        """매도 주문이 KIS 확인 대기 중이면 True — 중복 매도 방지"""
        ts = self._sell_pending.get(stock_code)
        if ts is None:
            return False
        if time.monotonic() - ts > KIS_SELL_PENDING_TIMEOUT_SEC:
            self._sell_pending.pop(stock_code, None)
            return False
        return True

    def _mark_sell_pending(self, stock_code: str) -> None:
        self._sell_pending[stock_code] = time.monotonic()
```

- [ ] **Step 3: `KIS_SELL_PENDING_TIMEOUT_SEC` 상수 추가**

`backend/app/worker/trading/defaults.py`에 추가:

```python
KIS_SELL_PENDING_TIMEOUT_SEC = KIS_SYNC_INTERVAL_SEC * 2  # 120초: KIS sync 2회분 대기
```

`engine.py` 상단 import에 추가:

```python
from app.worker.trading.defaults import (
    ...
    KIS_SELL_PENDING_TIMEOUT_SEC,
)
```

- [ ] **Step 4: `_execute_exit` 수정 — `update_after_sell`과 `exit_manager.clear()` 제거, `_mark_sell_pending` 추가**

변경 전:
```python
        if trade.status in ("filled", "simulated"):
            self._clear_exit_retry(holding.stock_code)
            await self._portfolio.update_after_sell(holding.stock_code, trade.quantity, trade.price)
            profit = calculate_net_profit(float(holding.average_buy_price), float(trade.price), trade.quantity)
            total_asset = await self._portfolio.get_total_asset()
            self._risk_manager.record_trade(holding.stock_code, trade.total_amount, profit, total_asset)
            self._record_exit_result(holding.stock_code, profit)
            if exit_signal.sell_ratio >= 1.0:
                self._exit_manager.clear(holding.stock_code)
            return True
```

변경 후:
```python
        if trade.status in ("filled", "simulated"):
            self._clear_exit_retry(holding.stock_code)
            self._mark_sell_pending(holding.stock_code)
            # holding은 건드리지 않음 — KIS sync가 실제 잔고 기반으로 갱신
            profit = calculate_net_profit(float(holding.average_buy_price), float(trade.price), trade.quantity)
            total_asset = await self._portfolio.get_total_asset()
            self._risk_manager.record_trade(holding.stock_code, trade.total_amount, profit, total_asset)
            self._record_exit_result(holding.stock_code, profit)
            # exit_manager.clear()도 호출하지 않음 — KIS sync가 holding 삭제 시 엔진 재시작으로 정리
            return True
```

- [ ] **Step 5: 장마감 강제 청산 경로도 동일 수정**

`_process_tick` 내 장마감 강제 청산 블록 (line ~929-934):

변경 전:
```python
            if trade.status in ("filled", "simulated"):
                self._clear_exit_retry(stock_code)
                await self._portfolio.update_after_sell(stock_code, trade.quantity, trade.price)
                self._exit_manager.clear(stock_code)
```

변경 후:
```python
            if trade.status in ("filled", "simulated"):
                self._clear_exit_retry(stock_code)
                self._mark_sell_pending(stock_code)
```

- [ ] **Step 6: `_force_close_all_if_market_closed` 경로도 동일 수정**

변경 전 (line ~770-774):
```python
                if trade.status in ("filled", "simulated"):
                    self._clear_exit_retry(h.stock_code)
                    await self._portfolio.update_after_sell(h.stock_code, trade.quantity, trade.price)
                    if self._exit_manager:
                        self._exit_manager.clear(h.stock_code)
```

변경 후:
```python
                if trade.status in ("filled", "simulated"):
                    self._clear_exit_retry(h.stock_code)
                    self._mark_sell_pending(h.stock_code)
```

- [ ] **Step 7: exit 체크 진입부에 sell pending 가드 추가**

틱 기반 청산 체크 (line ~938) — `_is_exit_retry_blocked` 체크 바로 아래에 추가:

변경 전:
```python
        if holding and self._exit_manager and self._can_check_exit_now(now_kst):
            if self._is_exit_retry_blocked(stock_code, time.monotonic()):
                return
```

변경 후:
```python
        if holding and self._exit_manager and self._can_check_exit_now(now_kst):
            if self._is_sell_pending(stock_code):
                return
            if self._is_exit_retry_blocked(stock_code, time.monotonic()):
                return
```

장마감 강제 청산 (line ~924) 에도 동일:

변경 전:
```python
        if holding and current_time >= market_close_time:
            if self._is_exit_retry_blocked(stock_code, time.monotonic()):
                return
```

변경 후:
```python
        if holding and current_time >= market_close_time:
            if self._is_sell_pending(stock_code):
                return
            if self._is_exit_retry_blocked(stock_code, time.monotonic()):
                return
```

- [ ] **Step 8: `_check_held_positions`에도 sell pending 가드 추가**

변경 전 (line ~680-682):
```python
            if self._is_exit_retry_blocked(h.stock_code, now_mono):
                continue
```

변경 후:
```python
            if self._is_sell_pending(h.stock_code):
                continue
            if self._is_exit_retry_blocked(h.stock_code, now_mono):
                continue
```

- [ ] **Step 9: 테스트 실행**

Run: `cd backend && python3 -m pytest tests/trading_engine/test_exit_manager.py tests/engine/test_multi_engine_holding_sync.py -q`
Expected: 전체 PASS

- [ ] **Step 10: Commit**

```bash
git add backend/app/worker/trading/defaults.py backend/app/worker/trading/strategy/scalping/engine.py
git commit -m "refactor(scalping): 매도 체결 시 holding 직접 변경 제거 — KIS sync 위임

매도 'filled' 시 update_after_sell 대신 _sell_pending으로 중복 매도 방지.
KIS sync(60초)가 실제 잔고 기반으로 holding을 갱신하도록 위임.
exit_manager.clear()도 제거하여 exit 상태 보존."
```

---

### Task 2: 데이트레이딩 엔진 — 동일 패턴 적용

**Files:**
- Modify: `backend/app/worker/trading/strategy/daytrading/engine.py`

- [ ] **Step 1: `_sell_pending` dict 초기화 추가**

`__init__`에서 적절한 위치에 추가:

```python
        self._sell_pending: dict[str, float] = {}
```

- [ ] **Step 2: 헬퍼 메서드 추가**

스캘핑과 동일한 `_is_sell_pending`, `_mark_sell_pending` 메서드 추가.
`KIS_SELL_PENDING_TIMEOUT_SEC` import 추가.

```python
    def _is_sell_pending(self, stock_code: str) -> bool:
        ts = self._sell_pending.get(stock_code)
        if ts is None:
            return False
        if time.monotonic() - ts > KIS_SELL_PENDING_TIMEOUT_SEC:
            self._sell_pending.pop(stock_code, None)
            return False
        return True

    def _mark_sell_pending(self, stock_code: str) -> None:
        self._sell_pending[stock_code] = time.monotonic()
```

- [ ] **Step 3: `_execute_exit` 수정**

변경 전 (line ~750-755):
```python
        if trade and trade.status in ("filled", "simulated"):
            await self._portfolio.update_after_sell(holding.stock_code, trade.quantity, trade.price)
            profit = calculate_net_profit(...)
            if exit_signal.sell_ratio >= 1.0:
                self._exit_mgr.clear(holding.stock_code)
```

변경 후:
```python
        if trade and trade.status in ("filled", "simulated"):
            self._mark_sell_pending(holding.stock_code)
            profit = calculate_net_profit(...)
            # exit_mgr.clear() 제거 — KIS sync가 holding 정리 시까지 상태 보존
```

(profit 이하 손실 기록/risk 로직은 그대로 유지)

- [ ] **Step 4: `_force_exit_all` 수정**

변경 전 (line ~827-829):
```python
                    if trade and trade.status in ("filled", "simulated"):
                        await self._portfolio.update_after_sell(h.stock_code, trade.quantity, trade.price)
                        self._exit_mgr.clear(h.stock_code)
```

변경 후:
```python
                    if trade and trade.status in ("filled", "simulated"):
                        self._mark_sell_pending(h.stock_code)
```

- [ ] **Step 5: exit 체크 진입부에 sell pending 가드 추가**

`_check_held_positions` 루프 내 각 종목 체크 시작부에:

```python
            if self._is_sell_pending(h.stock_code):
                continue
```

- [ ] **Step 6: 테스트 실행**

Run: `cd backend && python3 -m pytest tests/ -q --ignore=tests/engine/test_trading_calendar.py --ignore=tests/trading_engine/ai_advisor/test_gemini_advisor.py -x 2>&1 | tail -5`
Expected: 전체 PASS (기존 실패 test_order_execution_reconciliation 제외)

- [ ] **Step 7: Commit**

```bash
git add backend/app/worker/trading/strategy/daytrading/engine.py
git commit -m "refactor(daytrading): 매도 체결 시 holding 직접 변경 제거 — KIS sync 위임"
```

---

### Task 3: 나머지 엔진 (swing, pullback, closing_price) — 동일 패턴 적용

**Files:**
- Modify: `backend/app/worker/trading/strategy/swing/engine.py`
- Modify: `backend/app/worker/trading/strategy/pullback/engine.py`
- Modify: `backend/app/worker/trading/strategy/closing_price/engine.py`

각 엔진에 동일한 패턴 적용:
1. `_sell_pending` dict 추가
2. `_is_sell_pending`, `_mark_sell_pending` 헬퍼 추가
3. 모든 `update_after_sell` 호출을 `_mark_sell_pending`으로 교체
4. 모든 `exit_manager.clear()` (매도 경로) 제거
5. exit 체크 진입부에 sell pending 가드 추가

- [ ] **Step 1: swing 엔진 수정**
- [ ] **Step 2: pullback 엔진 수정**
- [ ] **Step 3: closing_price 엔진 수정**
- [ ] **Step 4: 테스트 실행 및 Commit**

---

### Task 4: 통합 검증

- [ ] **Step 1: 전체 테스트 실행**

```bash
cd backend && python3 -m pytest tests/engine/ tests/trading_engine/ tests/exit_rules/ -q --ignore=tests/engine/test_trading_calendar.py --ignore=tests/trading_engine/ai_advisor/test_gemini_advisor.py
```

- [ ] **Step 2: import 정리 — 미사용 `update_after_sell` import 확인**

`update_after_sell`이 이제 엔진에서 호출되지 않지만, `PortfolioManager` 클래스 자체는 유지 (KIS sync 등 다른 곳에서 필요할 수 있음).

- [ ] **Step 3: 최종 Commit**

```bash
git add -A
git commit -m "refactor: 전 전략 엔진 매도 시 holding 직접 변경 제거 — KIS sync 위임 완료"
```
