# 매수 수량 결정 체계 재설계 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 하드코딩 폴백 기반의 매수 수량 계산을 KIS 예수금 + 전략별 배분 기반의 중앙 집중형 CapitalManager로 교체한다.

**Architecture:** 신규 `CapitalManager` 클래스가 장 시작 시 KIS API로 예수금을 조회하고, 전략별 배분금 관리 + 수량 계산 + 로컬 차감 추적을 담당한다. `MultiStrategyEngine`이 생성하여 각 전략 엔진에 주입하고, 5개 엔진의 기존 수량 계산 코드를 `CapitalManager.calculate_quantity()` 위임으로 교체한다.

**Tech Stack:** Python 3.12, asyncio, SQLAlchemy (AsyncSession), KIS REST API, pytest + pytest-asyncio

**Spec:** `docs/superpowers/specs/2026-04-10-buy-quantity-redesign-design.md`

---

## 파일 구조

| 구분 | 파일 | 역할 |
|------|------|------|
| **신규** | `backend/app/worker/trading/capital_manager.py` | CapitalManager 클래스 |
| **신규** | `backend/tests/worker/trading/test_capital_manager.py` | CapitalManager 단위 테스트 |
| **수정** | `backend/app/worker/trading/multi_engine.py` | CapitalManager 생성 + 주입 |
| **수정** | `backend/app/worker/trading/strategy/scalping/engine.py` | 수량 계산 교체 + reserve/release |
| **수정** | `backend/app/worker/trading/strategy/swing/engine.py` | 수량 계산 교체 (2곳) + reserve/release |
| **수정** | `backend/app/worker/trading/strategy/daytrading/engine.py` | 수량 계산 교체 + reserve/release |
| **수정** | `backend/app/worker/trading/strategy/pullback/engine.py` | 수량 계산 교체 + reserve/release |
| **수정** | `backend/app/worker/trading/strategy/closing_price/engine.py` | 수량 계산 교체 + reserve/release |
| **수정** | `backend/app/worker/trading/defaults.py` | DEFAULT_INITIAL_CAPITAL 제거 |
| **수정** | `backend/tests/worker/trading/test_multi_engine.py` | MultiEngine 통합 테스트 추가 |

---

### Task 1: CapitalManager 단위 테스트 작성

**Files:**
- Create: `backend/tests/worker/trading/test_capital_manager.py`

- [ ] **Step 1: 테스트 파일 생성**

```python
"""CapitalManager 단위 테스트"""

from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.capital_manager import CapitalManager


@pytest.fixture
def mock_kis():
    kis = AsyncMock()
    balance = MagicMock()
    balance.deposit = 10_000_000  # 예수금 1000만원
    kis.get_balance.return_value = balance
    return kis


@pytest.fixture
def allocations():
    return {
        "scalping": 0.25,
        "daytrading": 0.25,
        "swing": 0.10,
        "pullback": 0.10,
        "closing_price": 0.10,
    }


@pytest.fixture
def cm(mock_kis, allocations):
    return CapitalManager(kis_client=mock_kis, allocations=allocations)


class TestInitialize:
    @pytest.mark.asyncio
    async def test_sets_total_available_from_kis_deposit(self, cm, mock_kis):
        await cm.initialize()
        assert cm.total_available == 10_000_000
        mock_kis.get_balance.assert_awaited_once()

    @pytest.mark.asyncio
    async def test_resets_used_to_zero(self, cm):
        cm.reserve("scalping", 500_000)
        await cm.initialize()
        assert cm.get_remaining_capital("scalping") == cm.get_allocated_capital("scalping")

    @pytest.mark.asyncio
    async def test_raises_on_kis_failure(self, cm, mock_kis):
        mock_kis.get_balance.side_effect = Exception("KIS API 오류")
        with pytest.raises(Exception, match="KIS API 오류"):
            await cm.initialize()


class TestGetAllocatedCapital:
    @pytest.mark.asyncio
    async def test_returns_correct_amount(self, cm):
        await cm.initialize()
        assert cm.get_allocated_capital("scalping") == 2_500_000  # 1000만 * 0.25
        assert cm.get_allocated_capital("swing") == 1_000_000  # 1000만 * 0.10

    @pytest.mark.asyncio
    async def test_unknown_strategy_returns_zero(self, cm):
        await cm.initialize()
        assert cm.get_allocated_capital("unknown") == 0


class TestGetRemainingCapital:
    @pytest.mark.asyncio
    async def test_full_remaining_before_any_reserve(self, cm):
        await cm.initialize()
        assert cm.get_remaining_capital("scalping") == 2_500_000

    @pytest.mark.asyncio
    async def test_decreases_after_reserve(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 1_000_000)
        assert cm.get_remaining_capital("scalping") == 1_500_000

    @pytest.mark.asyncio
    async def test_increases_after_release(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 1_000_000)
        cm.release("scalping", 500_000)
        assert cm.get_remaining_capital("scalping") == 2_000_000


class TestCalculateQuantity:
    @pytest.mark.asyncio
    async def test_normal_calculation(self, cm):
        await cm.initialize()
        # scalping: 잔여 250만 * position_ratio 0.2 = 50만 / 5만원 = 10주
        qty = cm.calculate_quantity("scalping", current_price=50_000, position_ratio=0.2)
        assert qty == 10

    @pytest.mark.asyncio
    async def test_returns_zero_when_insufficient(self, cm):
        await cm.initialize()
        # swing: 잔여 100만 * ratio 0.05 = 5만원, 가격 10만원 → 0주
        qty = cm.calculate_quantity("swing", current_price=100_000, position_ratio=0.05)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_reflects_reserve(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 2_500_000)  # 배분금 전액 사용
        qty = cm.calculate_quantity("scalping", current_price=50_000, position_ratio=0.2)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_high_price_stock(self, cm):
        await cm.initialize()
        # scalping: 잔여 250만 * 0.2 = 50만, 가격 100만원 → 0주
        qty = cm.calculate_quantity("scalping", current_price=1_000_000, position_ratio=0.2)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_low_price_stock(self, cm):
        await cm.initialize()
        # scalping: 잔여 250만 * 0.2 = 50만 / 500원 = 1000주
        qty = cm.calculate_quantity("scalping", current_price=500, position_ratio=0.2)
        assert qty == 1000


class TestReserveRelease:
    @pytest.mark.asyncio
    async def test_reserve_accumulates(self, cm):
        await cm.initialize()
        cm.reserve("scalping", 100_000)
        cm.reserve("scalping", 200_000)
        assert cm.get_remaining_capital("scalping") == 2_200_000

    @pytest.mark.asyncio
    async def test_release_does_not_go_below_zero(self, cm):
        await cm.initialize()
        cm.release("scalping", 9_999_999)
        assert cm.get_remaining_capital("scalping") == cm.get_allocated_capital("scalping")
```

- [ ] **Step 2: 테스트 실행 — 실패 확인**

Run: `cd backend && python -m pytest tests/worker/trading/test_capital_manager.py -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'app.worker.trading.capital_manager'`

---

### Task 2: CapitalManager 구현

**Files:**
- Create: `backend/app/worker/trading/capital_manager.py`

- [ ] **Step 1: CapitalManager 클래스 구현**

```python
"""중앙 집중형 자금 관리 — 전략별 배분 + 수량 계산 + 로컬 차감 추적"""

import structlog

from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


class CapitalManager:
    """전략별 매수 가용자금 및 수량 계산을 중앙 관리

    장 시작 시 KIS API로 예수금을 조회하고,
    이후 매수/매도 체결 시 로컬에서 사용금액을 차감/복원한다.
    """

    def __init__(self, kis_client: KisDomesticStock, allocations: dict[str, float]) -> None:
        self._kis = kis_client
        self._allocations = allocations
        self._total_available: int = 0
        self._used: dict[str, int] = {}

    async def initialize(self) -> None:
        """KIS API로 예수금 조회하여 초기화. 실패 시 예외 전파."""
        balance = await self._kis.get_balance()
        self._total_available = balance.deposit
        self._used = {strategy: 0 for strategy in self._allocations}
        logger.info(
            "자금 관리 초기화 완료",
            deposit=self._total_available,
            allocations=self._allocations,
        )

    @property
    def total_available(self) -> int:
        return self._total_available

    def get_allocated_capital(self, strategy: str) -> int:
        """전략의 총 배분금액"""
        pct = self._allocations.get(strategy, 0.0)
        return int(self._total_available * pct)

    def get_remaining_capital(self, strategy: str) -> int:
        """전략의 잔여 가용금액 (배분금 - 사용 중)"""
        return self.get_allocated_capital(strategy) - self._used.get(strategy, 0)

    def calculate_quantity(self, strategy: str, current_price: int, position_ratio: float) -> int:
        """매수 수량 계산: 잔여금 × position_ratio / 현재가"""
        remaining = self.get_remaining_capital(strategy)
        invest_amount = int(remaining * position_ratio)
        if invest_amount < current_price:
            return 0
        return invest_amount // current_price

    def reserve(self, strategy: str, amount: int) -> None:
        """매수 체결 후 사용금액 차감"""
        self._used[strategy] = self._used.get(strategy, 0) + amount
        logger.debug("자금 차감", strategy=strategy, amount=amount, remaining=self.get_remaining_capital(strategy))

    def release(self, strategy: str, amount: int) -> None:
        """매도 체결 후 사용금액 복원"""
        self._used[strategy] = max(0, self._used.get(strategy, 0) - amount)
        logger.debug("자금 복원", strategy=strategy, amount=amount, remaining=self.get_remaining_capital(strategy))
```

- [ ] **Step 2: 테스트 실행 — 통과 확인**

Run: `cd backend && python -m pytest tests/worker/trading/test_capital_manager.py -v`
Expected: 모든 테스트 PASS

- [ ] **Step 3: 커밋**

```bash
git add backend/app/worker/trading/capital_manager.py backend/tests/worker/trading/test_capital_manager.py
git commit -m "feat: CapitalManager 클래스 + 단위 테스트 추가

KIS 예수금 기반 전략별 자금 배분, 수량 계산, 로컬 차감 추적"
```

---

### Task 3: MultiStrategyEngine에 CapitalManager 통합

**Files:**
- Modify: `backend/app/worker/trading/multi_engine.py:75-131`

- [ ] **Step 1: import 추가**

`multi_engine.py` 상단에 import 추가:

```python
# 기존 import 뒤에 추가
from app.worker.trading.capital_manager import CapitalManager
```

- [ ] **Step 2: CapitalManager 생성 및 initialize() 호출**

`_run_cycle()` 메서드에서 기존 GlobalRiskManager 생성 부분(라인 101-104)을 교체:

기존:
```python
        GlobalRiskManager(
            total_capital=10_000_000,
            allocations=allocations,
        )
```

변경:
```python
        # 5-1. CapitalManager 생성 + KIS 예수금 초기화
        capital_manager = CapitalManager(kis_client=kis_stock, allocations=allocations)
        try:
            await capital_manager.initialize()
        except Exception:
            logger.exception("CapitalManager 초기화 실패 — 이번 사이클 스킵")
            return

        # 5-2. GlobalRiskManager에 실제 자본금 전달
        global_risk = GlobalRiskManager(
            total_capital=capital_manager.total_available,
            allocations=allocations,
        )
```

- [ ] **Step 3: 엔진 생성 시 capital_manager 전달**

기존 엔진 생성 코드(라인 121-126)를 수정:

기존:
```python
            engine = engine_cls(
                engine_db,
                self._redis,
                strategy_config=cfg.config,
                order_gateway=order_gateway,
            )
```

변경:
```python
            engine = engine_cls(
                engine_db,
                self._redis,
                strategy_config=cfg.config,
                order_gateway=order_gateway,
                capital_manager=capital_manager,
            )
```

- [ ] **Step 4: 테스트 실행**

Run: `cd backend && python -m pytest tests/worker/trading/test_multi_engine.py -v`
Expected: 기존 테스트 PASS (엔진 생성자가 **kwargs나 optional 파라미터로 처리)

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/trading/multi_engine.py
git commit -m "feat: MultiEngine에 CapitalManager 생성 및 엔진 주입 추가

- KIS 예수금 초기화 실패 시 사이클 스킵
- GlobalRiskManager에 실제 자본금 전달 (하드코딩 1000만원 제거)"
```

---

### Task 4: scalping 엔진 수량 계산 교체

**Files:**
- Modify: `backend/app/worker/trading/strategy/scalping/engine.py:62-108, 1245-1310`

- [ ] **Step 1: 생성자에 capital_manager 파라미터 추가**

기존 `__init__` (라인 62-108)에 파라미터 추가:

기존:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
    ) -> None:
```

변경:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
        capital_manager=None,
    ) -> None:
```

`__init__` 본문에 추가:
```python
        self._capital_manager = capital_manager
```

- [ ] **Step 2: 수량 계산 로직 교체**

기존 (라인 1245-1250):
```python
        total_asset = await self._portfolio.get_total_asset()
        if total_asset <= 0:
            total_asset = DEFAULT_INITIAL_CAPITAL  # 보유 자산 없을 시 기본 1000만원 가정

        max_invest_per_trade = int(total_asset * self._risk_manager.max_position_ratio)
        quantity = max(1, max_invest_per_trade // current_price)
```

변경:
```python
        if self._capital_manager:
            quantity = self._capital_manager.calculate_quantity(
                self._strategy_type, current_price, self._risk_manager.max_position_ratio,
            )
            if quantity == 0:
                logger.info("가용자금 부족으로 매수 스킵", stock_code=stock_code, strategy=self._strategy_type)
                return
        else:
            total_asset = await self._portfolio.get_total_asset()
            if total_asset <= 0:
                total_asset = DEFAULT_INITIAL_CAPITAL
            max_invest_per_trade = int(total_asset * self._risk_manager.max_position_ratio)
            quantity = max(1, max_invest_per_trade // current_price)
```

- [ ] **Step 3: 매수 체결 후 reserve 호출 추가**

기존 (라인 1307-1308):
```python
            if trade.status in ("filled", "simulated"):
                await self._portfolio.update_after_buy(stock_code, trade.stock_name, trade.quantity, trade.price)
```

변경 (update_after_buy 다음 줄에 추가):
```python
            if trade.status in ("filled", "simulated"):
                await self._portfolio.update_after_buy(stock_code, trade.stock_name, trade.quantity, trade.price)
                if self._capital_manager:
                    self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
```

- [ ] **Step 4: 매도 체결 후 release 호출 추가**

scalping 엔진의 매도 체결 확인 지점 (라인 ~210, `_mark_sell_pending` 호출 부분). 매도 체결이 확인되는 모든 곳에서 `_mark_sell_pending` 호출 직후에 release 추가:

```python
                self._mark_sell_pending(h.stock_code)
                if self._capital_manager:
                    self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
```

이 패턴을 scalping 엔진의 모든 매도 체결 지점에 적용 (라인 ~210, ~790, ~950).

- [ ] **Step 5: 테스트 실행**

Run: `cd backend && python -m pytest tests/worker/trading/test_scalping_engine.py -v`
Expected: 기존 테스트 PASS

- [ ] **Step 6: 커밋**

```bash
git add backend/app/worker/trading/strategy/scalping/engine.py
git commit -m "feat(scalping): 수량 계산을 CapitalManager로 위임 + reserve/release 연동"
```

---

### Task 5: swing 엔진 수량 계산 교체

**Files:**
- Modify: `backend/app/worker/trading/strategy/swing/engine.py:92-135, 521-577, 899-941, 매도 지점`

- [ ] **Step 1: 생성자에 capital_manager 파라미터 추가**

기존 `__init__` (라인 92~)에 파라미터 추가:

기존:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
    ) -> None:
```

변경:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
        capital_manager=None,
    ) -> None:
```

`__init__` 본문에 추가:
```python
        self._capital_manager = capital_manager
```

- [ ] **Step 2: RSI 모멘텀 진입 수량 교체 (첫 번째 위치)**

기존 (라인 531-537):
```python
                total_asset = await self._portfolio.get_total_asset()
                if total_asset <= 0:
                    from app.config import settings as _settings

                    total_asset = _settings.default_initial_capital
                max_amount = int(total_asset * position_ratio)
                quantity = max(1, max_amount // current_price)
```

변경:
```python
                if self._capital_manager:
                    quantity = self._capital_manager.calculate_quantity(
                        self._strategy_type, current_price, position_ratio,
                    )
                    if quantity == 0:
                        logger.info("가용자금 부족", stock_code=candidate.stock_code, strategy=self._strategy_type)
                        continue
                else:
                    from app.config import settings as _settings

                    total_asset = await self._portfolio.get_total_asset()
                    if total_asset <= 0:
                        total_asset = _settings.default_initial_capital
                    max_amount = int(total_asset * position_ratio)
                    quantity = max(1, max_amount // current_price)
```

- [ ] **Step 3: 추가매수 수량 교체 (두 번째 위치)**

기존 (라인 908-912):
```python
                total_asset = await self._portfolio.get_total_asset()
                if total_asset <= 0:
                    total_asset = settings.default_initial_capital
                max_amount = int(total_asset * position_ratio)
                quantity = max(1, max_amount // current_price)
```

변경:
```python
                if self._capital_manager:
                    quantity = self._capital_manager.calculate_quantity(
                        self._strategy_type, current_price, position_ratio,
                    )
                    if quantity == 0:
                        logger.info("가용자금 부족 (추가매수)", stock_code=candidate.stock_code, strategy=self._strategy_type)
                        continue
                else:
                    total_asset = await self._portfolio.get_total_asset()
                    if total_asset <= 0:
                        total_asset = settings.default_initial_capital
                    max_amount = int(total_asset * position_ratio)
                    quantity = max(1, max_amount // current_price)
```

- [ ] **Step 4: 매수 체결 후 reserve 추가**

RSI 모멘텀 매수 체결 (라인 ~563-569) — `update_after_buy` 다음 줄에:
```python
                if trade.status in ("filled", "simulated"):
                    await self._portfolio.update_after_buy(
                        candidate.stock_code,
                        candidate.corp_name,
                        trade.quantity,
                        trade.price,
                    )
                    if self._capital_manager:
                        self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
```

추가매수 체결 (라인 ~941) — 동일 패턴 적용:
```python
                    if self._capital_manager:
                        self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
```

- [ ] **Step 5: 매도 체결 후 release 추가**

swing 엔진의 매도 체결 지점 (라인 ~725, ~1109의 `_mark_sell_pending` 호출 후):
```python
                        self._mark_sell_pending(h.stock_code)
                        if self._capital_manager:
                            self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
```

- [ ] **Step 6: 테스트 실행**

Run: `cd backend && python -m pytest tests/ -k swing -v`
Expected: PASS

- [ ] **Step 7: 커밋**

```bash
git add backend/app/worker/trading/strategy/swing/engine.py
git commit -m "feat(swing): 수량 계산을 CapitalManager로 위임 + reserve/release 연동

RSI 모멘텀 진입 + 추가매수 두 곳 모두 교체"
```

---

### Task 6: daytrading 엔진 수량 계산 교체

**Files:**
- Modify: `backend/app/worker/trading/strategy/daytrading/engine.py:53-79, 725-758, 760-781`

- [ ] **Step 1: 생성자에 capital_manager 파라미터 추가**

기존 `__init__` (라인 53~):

기존:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
    ) -> None:
```

변경:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
        capital_manager=None,
    ) -> None:
```

`__init__` 본문에 추가:
```python
        self._capital_manager = capital_manager
```

- [ ] **Step 2: _execute_buy 수량 계산 교체**

기존 (라인 726-730):
```python
        total_asset = await self._portfolio.get_total_asset()
        if total_asset <= 0:
            total_asset = DEFAULT_INITIAL_CAPITAL
        buy_amount = int(total_asset * self._position_ratio)
        quantity = max(1, buy_amount // current_price)
```

변경:
```python
        if self._capital_manager:
            quantity = self._capital_manager.calculate_quantity(
                self._strategy_type, current_price, self._position_ratio,
            )
            if quantity == 0:
                logger.info("가용자금 부족으로 매수 스킵", stock_code=stock_code, strategy=self._strategy_type)
                return
        else:
            total_asset = await self._portfolio.get_total_asset()
            if total_asset <= 0:
                total_asset = DEFAULT_INITIAL_CAPITAL
            buy_amount = int(total_asset * self._position_ratio)
            quantity = max(1, buy_amount // current_price)
```

- [ ] **Step 3: 매수 체결 후 reserve 추가**

기존 (라인 746-748):
```python
        if trade and trade.status in ("filled", "simulated"):
            actual_price = trade.price or current_price
            await self._portfolio.update_after_buy(stock_code, trade.quantity, actual_price)
```

변경 (`update_after_buy` 다음 줄에 추가):
```python
        if trade and trade.status in ("filled", "simulated"):
            actual_price = trade.price or current_price
            await self._portfolio.update_after_buy(stock_code, trade.quantity, actual_price)
            if self._capital_manager:
                self._capital_manager.reserve(self._strategy_type, actual_price * trade.quantity)
```

- [ ] **Step 4: 매도 체결 후 release 추가**

`_execute_exit` 메서드 (라인 ~777-778) 및 기타 매도 지점의 `_mark_sell_pending` 호출 후:
```python
            self._mark_sell_pending(holding.stock_code)
            if self._capital_manager:
                self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
```

라인 ~855의 일괄 청산 매도에도 동일 패턴 적용.

- [ ] **Step 5: 테스트 실행**

Run: `cd backend && python -m pytest tests/ -k daytrading -v`
Expected: PASS

- [ ] **Step 6: 커밋**

```bash
git add backend/app/worker/trading/strategy/daytrading/engine.py
git commit -m "feat(daytrading): 수량 계산을 CapitalManager로 위임 + reserve/release 연동"
```

---

### Task 7: pullback 엔진 수량 계산 교체

**Files:**
- Modify: `backend/app/worker/trading/strategy/pullback/engine.py:46-72, 398-434, 매도 지점`

- [ ] **Step 1: 생성자에 capital_manager 파라미터 추가**

기존 `__init__` (라인 46~):

기존:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
    ) -> None:
```

변경:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
        capital_manager=None,
    ) -> None:
```

`__init__` 본문에 추가:
```python
        self._capital_manager = capital_manager
```

- [ ] **Step 2: 수량 계산 교체**

기존 (라인 398-404):
```python
                total_asset = await self._portfolio.get_total_asset()
                if total_asset <= 0:
                    total_asset = DEFAULT_INITIAL_CAPITAL

                position_ratio = self._cfg["position_ratio"]
                max_amount = int(total_asset * position_ratio)
                quantity = max(1, max_amount // current_price)
```

변경:
```python
                position_ratio = self._cfg["position_ratio"]
                if self._capital_manager:
                    quantity = self._capital_manager.calculate_quantity(
                        self._strategy_type, current_price, position_ratio,
                    )
                    if quantity == 0:
                        logger.info("가용자금 부족", stock_code=c.stock_code, strategy=self._strategy_type)
                        continue
                else:
                    total_asset = await self._portfolio.get_total_asset()
                    if total_asset <= 0:
                        total_asset = DEFAULT_INITIAL_CAPITAL
                    max_amount = int(total_asset * position_ratio)
                    quantity = max(1, max_amount // current_price)
```

- [ ] **Step 3: 매수 체결 후 reserve 추가**

라인 ~433의 `update_after_buy` 다음 줄에:
```python
                    if self._capital_manager:
                        self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
```

- [ ] **Step 4: 매도 체결 후 release 추가**

라인 ~528, ~570의 `_mark_sell_pending` 호출 후:
```python
                        if self._capital_manager:
                            self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
```

- [ ] **Step 5: 테스트 실행**

Run: `cd backend && python -m pytest tests/ -k pullback -v`
Expected: PASS

- [ ] **Step 6: 커밋**

```bash
git add backend/app/worker/trading/strategy/pullback/engine.py
git commit -m "feat(pullback): 수량 계산을 CapitalManager로 위임 + reserve/release 연동"
```

---

### Task 8: closing_price 엔진 수량 계산 교체

**Files:**
- Modify: `backend/app/worker/trading/strategy/closing_price/engine.py:47-71, 411-447, 매도 지점`

- [ ] **Step 1: 생성자에 capital_manager 파라미터 추가**

기존 `__init__` (라인 47~):

기존:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
    ) -> None:
```

변경:
```python
    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway=None,
        capital_manager=None,
    ) -> None:
```

`__init__` 본문에 추가:
```python
        self._capital_manager = capital_manager
```

- [ ] **Step 2: 수량 계산 교체**

기존 (라인 411-417):
```python
                total_asset = await self._portfolio.get_total_asset()
                if total_asset <= 0:
                    total_asset = DEFAULT_INITIAL_CAPITAL

                position_ratio = self._cfg["position_ratio"]
                max_amount = int(total_asset * position_ratio)
                quantity = max(1, max_amount // current_price)
```

변경:
```python
                position_ratio = self._cfg["position_ratio"]
                if self._capital_manager:
                    quantity = self._capital_manager.calculate_quantity(
                        self._strategy_type, current_price, position_ratio,
                    )
                    if quantity == 0:
                        logger.info("가용자금 부족", stock_code=c.stock_code, strategy=self._strategy_type)
                        continue
                else:
                    total_asset = await self._portfolio.get_total_asset()
                    if total_asset <= 0:
                        total_asset = DEFAULT_INITIAL_CAPITAL
                    max_amount = int(total_asset * position_ratio)
                    quantity = max(1, max_amount // current_price)
```

- [ ] **Step 3: 매수 체결 후 reserve 추가**

라인 ~447의 `update_after_buy` 다음 줄에:
```python
                    if self._capital_manager:
                        self._capital_manager.reserve(self._strategy_type, trade.price * trade.quantity)
```

- [ ] **Step 4: 매도 체결 후 release 추가**

라인 ~526의 `_mark_sell_pending` 호출 후:
```python
                        if self._capital_manager:
                            self._capital_manager.release(self._strategy_type, trade.price * trade.quantity)
```

- [ ] **Step 5: 테스트 실행**

Run: `cd backend && python -m pytest tests/ -k closing -v`
Expected: PASS

- [ ] **Step 6: 커밋**

```bash
git add backend/app/worker/trading/strategy/closing_price/engine.py
git commit -m "feat(closing_price): 수량 계산을 CapitalManager로 위임 + reserve/release 연동"
```

---

### Task 9: DEFAULT_INITIAL_CAPITAL 정리 및 리스크 체크 total_asset 인자 수정

**Files:**
- Modify: `backend/app/worker/trading/defaults.py:11`
- Modify: 5개 엔진의 `check_can_trade()` 호출에서 `total_asset` 인자 수정

- [ ] **Step 1: 각 엔진의 check_can_trade에서 total_asset 인자 확인**

`check_can_trade()`에 `total_asset`을 전달하는 코드가 있는 엔진들에서, `CapitalManager`가 있을 때는 `capital_manager.get_allocated_capital()`을 전달하도록 수정한다.

scalping (라인 ~1254-1258):
```python
        if self._capital_manager:
            risk_total_asset = self._capital_manager.get_allocated_capital(self._strategy_type)
        else:
            risk_total_asset = total_asset
        is_ok, reason = self._risk_manager.check_can_trade(
            stock_code, order_amount, risk_total_asset, current_holding_count,
        )
```

다른 엔진들도 동일 패턴 적용. `self._capital_manager`가 있으면 allocated capital을, 없으면 기존 total_asset을 사용.

- [ ] **Step 2: DEFAULT_INITIAL_CAPITAL import 정리**

각 엔진에서 `DEFAULT_INITIAL_CAPITAL`의 import가 아직 fallback 분기에 사용되므로, import는 유지한다. `CapitalManager`가 완전히 안정화된 후 후속 작업으로 fallback 분기와 import를 제거한다.

`defaults.py`의 `DEFAULT_INITIAL_CAPITAL` 상수에 deprecation 주석 추가:

기존 (라인 11):
```python
DEFAULT_INITIAL_CAPITAL = 10_000_000
```

변경:
```python
DEFAULT_INITIAL_CAPITAL = 10_000_000  # deprecated: CapitalManager 미주입 시 fallback 전용
```

- [ ] **Step 3: 전체 테스트 실행**

Run: `cd backend && python -m pytest tests/ -v --tb=short`
Expected: 모든 테스트 PASS

- [ ] **Step 4: 커밋**

```bash
git add -A
git commit -m "refactor: 리스크 체크 total_asset을 CapitalManager 기준으로 수정

- check_can_trade에 allocated capital 전달
- DEFAULT_INITIAL_CAPITAL에 deprecation 주석 추가"
```

---

### Task 10: 통합 검증 및 로그 확인

- [ ] **Step 1: 전체 테스트 스위트 실행**

Run: `cd backend && python -m pytest tests/ -v --tb=short`
Expected: 모든 테스트 PASS

- [ ] **Step 2: import 순환 참조 확인**

Run: `cd backend && python -c "from app.worker.trading.capital_manager import CapitalManager; print('OK')"`
Expected: `OK`

- [ ] **Step 3: 타입 체크 (있다면)**

Run: `cd backend && python -m mypy app/worker/trading/capital_manager.py --ignore-missing-imports 2>/dev/null || echo "mypy 미설치 — 스킵"`

- [ ] **Step 4: 최종 커밋 (필요 시)**

변경사항이 있다면:
```bash
git add -A
git commit -m "chore: 매수 수량 재설계 통합 검증 완료"
```
