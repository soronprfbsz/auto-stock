# 엔진 코드 리팩토링 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 멀티 엔진 코드의 미사용 로직 제거, 중복 공통화, 패턴 통일로 유지보수/확장성 확보

**Architecture:** OrderManager/SharedOrderGateway를 BaseOrderExecutor로 통합, KIS sync 로직 단일화, 공통 상수/유틸 모듈 분리, 데드 코드 완전 제거

**Tech Stack:** Python 3.13, FastAPI, SQLAlchemy AsyncSession, Redis, KIS API

---

## 파일 구조

| 변경 | 파일 | 역할 |
|------|------|------|
| Create | `backend/app/worker/engine/executor/base_executor.py` | 주문 실행 공통 베이스 클래스 |
| Create | `backend/app/worker/engine/defaults.py` | 엔진 공통 상수 (하드코딩 제거) |
| Modify | `backend/app/worker/engine/executor/order_manager.py` | BaseExecutor 상속으로 축소 |
| Modify | `backend/app/worker/engine/shared_order_gateway.py` | BaseExecutor 위임으로 축소 |
| Modify | `backend/app/worker/engine/multi_engine.py` | KIS sync 중복 제거 |
| Modify | `backend/app/worker/engine/engine.py` | 버그 수정 + exit 로직 추출 + 하드코딩 제거 |
| Modify | `backend/app/worker/swing/engine.py` | 데드 코드 제거 |
| Modify | `backend/app/worker/closing_price/engine.py` | stock_name 패턴 통일 |
| Modify | `backend/app/worker/engine/constants.py` | 누락 상수 추가 |

---

### Task 1: 공통 상수 모듈 생성 + 하드코딩 제거

**Files:**
- Create: `backend/app/worker/engine/defaults.py`
- Modify: `backend/app/worker/engine/constants.py`
- Modify: `backend/app/worker/engine/engine.py`

- [ ] **Step 1: `defaults.py` 생성 — 엔진 전역 상수**

```python
# backend/app/worker/engine/defaults.py
"""엔진 공통 기본값 — 하드코딩 대신 여기서 관리"""

# 캔들 관련
MIN_CANDLES_FOR_EVAL = 15
ATR_PERIOD = 14
MAX_CANDLES_TRACKED = 200

# 포지션
DEFAULT_INITIAL_CAPITAL = 10_000_000
DEFAULT_POSITION_RATIO = 0.10

# 주기 (초)
HOLDING_CHECK_INTERVAL_SEC = 30
KIS_SYNC_INTERVAL_SEC = 60

# Redis Streams
STREAM_KEY = "stream:market:tick"
STREAM_MAXLEN = 10000

# 환경
IS_DEV = False  # 런타임에 settings에서 설정

def init_defaults():
    """앱 시작 시 settings 기반으로 초기화"""
    from app.config import settings
    global IS_DEV
    IS_DEV = settings.app_env == "development"
```

- [ ] **Step 2: `constants.py`에 누락 상수 확인 (이미 있는 건 유지)**

```python
# backend/app/worker/engine/constants.py — 기존 유지, 확인만
EVAL_COOLDOWN_SEC = 30
MARKET_OPEN_BUFFER_MIN = 30
MARKET_CLOSE_EXIT_HOUR = 15
MARKET_CLOSE_EXIT_MIN = 20
AI_BLOCK_MIN_CONFIDENCE = 0.7
```

- [ ] **Step 3: `engine.py`에서 하드코딩된 값을 상수로 교체**

교체 대상:
- `10_000_000` → `DEFAULT_INITIAL_CAPITAL`
- `15` (min candles) → `MIN_CANDLES_FOR_EVAL`
- `14` (ATR period) → `ATR_PERIOD`
- `200` (max candles) → `MAX_CANDLES_TRACKED`
- `30` (holding check) → `HOLDING_CHECK_INTERVAL_SEC`
- `_IS_DEV` 로컬 정의 제거 → `defaults.IS_DEV` 사용

- [ ] **Step 4: 테스트 실행**

Run: `python -m pytest tests/ --tb=short`
Expected: 132 passed

- [ ] **Step 5: 커밋**

```bash
git commit -m "refactor(engine): 공통 상수 모듈 defaults.py 추출 + 하드코딩 제거"
```

---

### Task 2: 데드 코드 제거 (swing engine)

**Files:**
- Modify: `backend/app/worker/swing/engine.py`

- [ ] **Step 1: `_momentum_analyzer` 관련 코드 전부 제거**

제거 대상:
- `self._is_momentum = False` (line 114, 124)
- `self._momentum_analyzer = None` (line 115)
- `_momentum_scan()` 메서드 전체 (line 364-464)
- `if self._is_momentum:` 분기 전부
- `import json` (미사용)

- [ ] **Step 2: 테스트 실행**

Run: `python -m pytest tests/ --tb=short`

- [ ] **Step 3: 커밋**

```bash
git commit -m "refactor(swing): 데드 코드 제거 — momentum_analyzer, 미사용 import"
```

---

### Task 3: 주문 실행 공통화 — BaseOrderExecutor 추출

**Files:**
- Create: `backend/app/worker/engine/executor/base_executor.py`
- Modify: `backend/app/worker/engine/executor/order_manager.py`
- Modify: `backend/app/worker/engine/shared_order_gateway.py`

- [ ] **Step 1: `base_executor.py` 생성**

OrderManager와 SharedOrderGateway의 공통 로직 추출:
- `_build_trade()` — Trade 레코드 생성
- `_execute_order()` — KIS 주문 실행 + DB 기록 + stock 등록
- `_get_stock_name()` — stock_resolver 호출

```python
# backend/app/worker/engine/executor/base_executor.py
"""주문 실행 공통 베이스"""

from datetime import datetime, timezone

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trade.model import Trade
from app.common.stock_resolver import ensure_stock_registered, resolve_stock_name
from app.common.telegram import notify_trade_complete
from app.worker.engine.defaults import IS_DEV

logger = structlog.get_logger()


class BaseOrderExecutor:
    """OrderManager/SharedOrderGateway 공통 로직"""

    def __init__(self, kis_stock, db: AsyncSession) -> None:
        self._kis = kis_stock
        self._db = db

    async def _resolve_name(self, stock_code: str, stock_name: str | None) -> str:
        if stock_name and stock_name != stock_code:
            return stock_name
        return await resolve_stock_name(self._db, stock_code, self._kis)

    async def _register_stock(self, stock_code: str, stock_name: str) -> None:
        if stock_name and stock_name != stock_code:
            await ensure_stock_registered(self._db, stock_code, stock_name)

    async def _execute_order(
        self, strategy_type: str, stock_code: str, stock_name: str,
        side: str, quantity: int, price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
    ) -> Trade:
        record_price = estimated_price if estimated_price > 0 else price

        if IS_DEV:
            logger.info(f"{side} 주문 [DRY RUN]", stock_code=stock_code, quantity=quantity, price=record_price)
            trade = self._build_trade(
                strategy_type, stock_code, stock_name, side,
                quantity, record_price, ai_decision_id,
                status="simulated", kis_order_no="DRY_RUN",
            )
        else:
            logger.info(f"{side} 주문 실행", stock_code=stock_code, quantity=quantity, price=price)
            if side == "buy":
                result = await self._kis.buy_order(stock_code, quantity, price)
            else:
                result = await self._kis.sell_order(stock_code, quantity, price)
            trade = self._build_trade(
                strategy_type, stock_code, stock_name, side,
                quantity, record_price, ai_decision_id,
                status="filled" if result.is_success else "rejected",
                kis_order_no=result.order_no,
                error_message=result.message if not result.is_success else None,
            )

        self._db.add(trade)
        await self._db.commit()
        await self._db.refresh(trade)
        return trade

    def _build_trade(
        self, strategy_type: str, stock_code: str, stock_name: str,
        side: str, quantity: int, price: int,
        ai_decision_id: str | None, status: str,
        kis_order_no: str = "", error_message: str | None = None,
    ) -> Trade:
        return Trade(
            stock_code=stock_code,
            stock_name=stock_name,
            side=side,
            order_type="market" if price == 0 else "limit",
            quantity=quantity,
            price=price,
            total_amount=price * quantity,
            status=status,
            strategy_type=strategy_type,
            ai_decision_id=ai_decision_id,
            kis_order_no=kis_order_no,
            error_message=error_message,
            executed_at=datetime.now(timezone.utc) if status != "rejected" else None,
        )
```

- [ ] **Step 2: OrderManager를 BaseOrderExecutor 기반으로 축소**

```python
# backend/app/worker/engine/executor/order_manager.py
class OrderManager(BaseOrderExecutor):
    def __init__(self, kis_stock, db, strategy_type="swing"):
        super().__init__(kis_stock, db)
        self._strategy_type = strategy_type

    async def execute_buy(self, stock_code, quantity, price, **kwargs):
        stock_name = await self._resolve_name(stock_code, kwargs.get("stock_name"))
        await self._register_stock(stock_code, stock_name)
        return await self._execute_order(
            self._strategy_type, stock_code, stock_name,
            "buy", quantity, price,
            ai_decision_id=kwargs.get("ai_decision_id"),
            estimated_price=kwargs.get("estimated_price", 0),
        )

    async def execute_sell(self, stock_code, quantity, price, **kwargs):
        stock_name = await self._resolve_name(stock_code, kwargs.get("stock_name"))
        # 매도 전 holding 조회 (텔레그램 알림용)
        ...
        trade = await self._execute_order(...)
        if trade.status in ("filled", "simulated"):
            await notify_trade_complete(...)
        return trade
```

- [ ] **Step 3: SharedOrderGateway를 BaseOrderExecutor 위임으로 축소**

```python
# backend/app/worker/engine/shared_order_gateway.py
class SharedOrderGateway:
    def __init__(self, kis_stock, db):
        self._executor = BaseOrderExecutor(kis_stock, db)
        self._db = db
        self._stock_locks = {}

    async def execute_buy(self, strategy_type, stock_code, quantity, price, **kwargs):
        async with self._get_lock(stock_code):
            stock_name = await self._executor._resolve_name(stock_code, kwargs.get("stock_name"))
            await self._executor._register_stock(stock_code, stock_name)
            return await self._executor._execute_order(
                strategy_type, stock_code, stock_name, "buy", quantity, price, ...
            )
```

- [ ] **Step 4: 테스트 실행**
- [ ] **Step 5: 커밋**

```bash
git commit -m "refactor(executor): BaseOrderExecutor 추출 — OrderManager/SharedOrderGateway 중복 제거"
```

---

### Task 4: KIS sync 로직 단일화

**Files:**
- Modify: `backend/app/worker/engine/multi_engine.py`

- [ ] **Step 1: `_sync_holdings_with_kis()` 공통 메서드 추출**

`_global_holding_sync()`과 `_periodic_kis_sync()`의 공통 로직(95% 동일) 추출:

```python
async def _sync_holdings_with_kis(self, kis_stock) -> int:
    """KIS 잔고와 DB Holding 동기화. 변경 건수 반환."""
    # 공통 로직: DB vs KIS 비교, 삭제/추가/보정
    ...
    return changed
```

- [ ] **Step 2: `_global_holding_sync()` → `_sync_holdings_with_kis()` 호출**

```python
async def _global_holding_sync(self, kis_stock):
    try:
        changed = await self._sync_holdings_with_kis(kis_stock)
        logger.info("글로벌 잔고 동기화 완료", changed=changed)
    except Exception as e:
        logger.error("글로벌 잔고 동기화 실패", error=str(e))
```

- [ ] **Step 3: `_periodic_kis_sync()` → 루프 + `_sync_holdings_with_kis()` 호출**

```python
async def _periodic_kis_sync(self, kis_stock):
    while True:
        await asyncio.sleep(KIS_SYNC_INTERVAL_SEC)
        try:
            changed = await self._sync_holdings_with_kis(kis_stock)
            if changed:
                logger.info("KIS 주기 동기화 완료", changed=changed)
        except asyncio.CancelledError:
            return
        except Exception as e:
            logger.debug("KIS 주기 동기화 실패", error=str(e))
```

- [ ] **Step 4: `_watch_reload()`와 `_wait_for_reload()` 통합**

```python
async def _watch_reload(self, *, block_forever: bool = False):
    """reload 감시. block_forever=True면 활성 전략 없을 때 대기용."""
    pubsub = self._redis.pubsub()
    await pubsub.subscribe(RELOAD_CHANNEL)
    try:
        async for message in pubsub.listen():
            if message["type"] == "message":
                self._reload_requested = True
                return
    except asyncio.CancelledError:
        pass
    finally:
        await pubsub.unsubscribe(RELOAD_CHANNEL)
        await pubsub.aclose()
```

- [ ] **Step 5: 테스트 + 커밋**

```bash
git commit -m "refactor(multi-engine): KIS sync 중복 제거 + reload watcher 통합"
```

---

### Task 5: TradingEngine 버그 수정 + exit 로직 추출

**Files:**
- Modify: `backend/app/worker/engine/engine.py`

- [ ] **Step 1: gateway 호출에 `strategy_type` 누락 버그 수정**

```python
# 기존 (버그)
async def _execute_buy(self, stock_code, quantity, price, **kwargs):
    if self._order_gateway:
        return await self._order_gateway.execute_buy(self._strategy_type, stock_code, quantity, price, **kwargs)
# ↑ self._strategy_type이 이미 있지만 확인 필요
```

- [ ] **Step 2: `_execute_exit()` 메서드 추출**

`_check_held_positions()`과 `_process_tick()` 내 exit 로직 공통화:

```python
async def _execute_exit(self, holding, current_price: int, exit_signal) -> bool:
    """청산 실행. 성공 시 True 반환."""
    sell_qty = max(1, int(holding.quantity * exit_signal.sell_ratio))
    stock_name = await self._resolve_stock_name(holding.stock_code)
    trade = await self._execute_sell(
        holding.stock_code, sell_qty, current_price, stock_name=stock_name,
    )
    if trade.status in ("filled", "simulated"):
        await self._portfolio.update_after_sell(holding.stock_code, sell_qty, current_price)
        profit = calculate_net_profit(float(holding.average_buy_price), float(current_price), sell_qty)
        total_asset = await self._portfolio.get_total_asset()
        self._risk_manager.record_trade(holding.stock_code, current_price * sell_qty, profit, total_asset)
        if exit_signal.sell_ratio >= 1.0:
            self._exit_manager.clear(holding.stock_code)
        return True
    elif trade.status == "rejected":
        # 유령 holding 정리
        await self._portfolio.update_after_sell(holding.stock_code, holding.quantity, current_price)
        self._exit_manager.clear(holding.stock_code)
        return True
    return False
```

- [ ] **Step 3: `_check_held_positions()`와 `_process_tick()` exit 부분을 `_execute_exit()` 호출로 교체**

- [ ] **Step 4: `_resolve_stock_name()` 래퍼 제거 → 직접 `resolve_stock_name()` 호출**

- [ ] **Step 5: 테스트 + 커밋**

```bash
git commit -m "refactor(engine): exit 로직 추출 + gateway 버그 수정 + stock_name 래퍼 제거"
```

---

### Task 6: ClosingPriceEngine 패턴 통일

**Files:**
- Modify: `backend/app/worker/closing_price/engine.py`

- [ ] **Step 1: `resolve_stock_name` 직접 호출 패턴 확인 (이미 올바름)**
- [ ] **Step 2: `_IS_DEV` 대신 `defaults.IS_DEV` 사용 확인**
- [ ] **Step 3: 하드코딩된 `settings.mock_initial_capital` 참조를 `DEFAULT_INITIAL_CAPITAL`로 통일**
- [ ] **Step 4: 테스트 + 커밋**

```bash
git commit -m "refactor(closing-price): 패턴 통일 — 상수/import 정리"
```

---

### Task 7: collector STREAM_KEY 중복 제거

**Files:**
- Modify: `backend/app/worker/collector/handlers.py`

- [ ] **Step 1: `STREAM_KEY`를 `defaults.py`에서 import**

```python
# handlers.py
from app.worker.engine.defaults import STREAM_KEY, STREAM_MAXLEN
# 기존 로컬 정의 제거
```

- [ ] **Step 2: 테스트 + 커밋**

```bash
git commit -m "refactor(collector): STREAM_KEY 상수 공통 모듈에서 import"
```

---

### Task 8: 최종 검증 + 정리

- [ ] **Step 1: 전체 테스트 실행**

Run: `python -m pytest tests/ -v --tb=short`

- [ ] **Step 2: ruff 린트 실행**

Run: `ruff check app/ --fix`

- [ ] **Step 3: 미사용 import 정리**

Run: `ruff check app/ --select F401 --fix`

- [ ] **Step 4: 프론트엔드 빌드 확인**

Run: `cd frontend && npx tsc -b`

- [ ] **Step 5: 최종 커밋 + 푸시**

```bash
git commit -m "refactor(engine): 전체 엔진 코드 리팩토링 완료 — 중복 제거, 패턴 통일, 데드코드 정리"
git push origin main
```

---

## 예상 결과

| 지표 | Before | After |
|------|--------|-------|
| OrderManager+Gateway 중복 | ~300줄 | ~150줄 (BaseExecutor 공유) |
| KIS sync 중복 | ~130줄 | ~70줄 (단일 메서드) |
| 데드 코드 (momentum) | ~100줄 | 0줄 |
| 하드코딩된 상수 | 15+ 곳 | 0 (defaults.py 참조) |
| stock_name 래퍼 | 4개 | 0 (직접 호출) |
