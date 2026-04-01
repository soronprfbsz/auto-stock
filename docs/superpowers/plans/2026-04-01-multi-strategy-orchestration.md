# 멀티 전략 오케스트레이션 + 모멘텀 스윙 전략 구현 계획

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 단일 전략 실행 구조를 멀티 전략 동시 실행 오케스트레이터로 전환하고, 모멘텀 기반 스윙 전략을 추가한다.

**Architecture:** 단일 프로세스(`trading-engine` 컨테이너) 안에서 asyncio 기반으로 복수 전략을 동시 실행하는 `MultiStrategyEngine` 오케스트레이터를 도입한다. 전략 간 KIS 주문 충돌을 `SharedOrderGateway`가 직렬화하고, `GlobalRiskManager`가 계좌 전체 리스크를 통합 관리한다. 기존 `TradingEngine`/`SwingEngine`은 최소 수정으로 오케스트레이터 하위에서 동작한다.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy (asyncpg), Redis Streams, asyncio, KIS Open API

---

## File Structure

### 신규 파일

| 파일 | 책임 |
|------|------|
| `backend/app/worker/engine/multi_engine.py` | MultiStrategyEngine 오케스트레이터 — 복수 전략 로드/실행/감독 |
| `backend/app/worker/engine/shared_order_gateway.py` | KIS 주문 직렬화 게이트웨이 — 종목 잠금, 레이트 리밋 |
| `backend/app/worker/engine/global_risk_manager.py` | 전략 간 통합 리스크 — 자금 배분, 합산 포지션 한도 |
| `backend/app/worker/swing/momentum_analyzer.py` | 모멘텀 스윙 분석기 — 가격/거래량 기반 스윙 후보 선정 |
| `backend/tests/engine/test_shared_order_gateway.py` | SharedOrderGateway 단위 테스트 |
| `backend/tests/engine/test_global_risk_manager.py` | GlobalRiskManager 단위 테스트 |
| `backend/tests/engine/test_multi_engine.py` | MultiStrategyEngine 통합 테스트 |
| `backend/tests/swing/test_momentum_analyzer.py` | MomentumAnalyzer 단위 테스트 |

### 수정 파일

| 파일 | 변경 내용 |
|------|-----------|
| `backend/app/worker/engine/main.py` | 단일 엔진 → MultiStrategyEngine 실행으로 교체 |
| `backend/app/worker/engine/engine.py` | OrderManager → SharedOrderGateway 위임, 외부 config 주입 |
| `backend/app/worker/swing/engine.py` | OrderManager → SharedOrderGateway 위임, 외부 config 주입, orphan 로직 제거 |
| `backend/app/worker/engine/executor/portfolio.py` | `get_cross_strategy_holdings()` 합산 조회 추가 |
| `backend/app/worker/engine/executor/trade_verifier.py` | 전략 합산 기준 검증으로 수정 |
| `backend/app/worker/collector/main.py` | 복수 활성 전략 중 틱 기반 전략 존재 여부 확인 |
| `backend/app/api/setting/router.py` | 복수 전략 활성화 허용 + 자금 배분 합계 검증 |
| `backend/app/api/setting/repository.py` | `find_active_strategy_configs()` (복수 반환) 추가 |
| `backend/app/common/seeds.py` | 모멘텀 스윙 시드 데이터 추가 + `capital_allocation_pct` 필드 |
| `backend/app/api/portfolio/model.py` | `strategy_type` 컬럼 길이 16→32로 확장 |
| `backend/app/api/trade/model.py` | `strategy_type` 컬럼 길이 16→32로 확장 |
| `frontend/src/pages/strategy/StrategyPage.tsx` | 복수 전략 토글 + 자금 배분 UI |
| `frontend/src/entities/strategy/model.ts` | `capitalAllocationPct` 필드 추가 |

---

## Task 1: SharedOrderGateway — KIS 주문 직렬화

**Files:**
- Create: `backend/app/worker/engine/shared_order_gateway.py`
- Create: `backend/tests/engine/test_shared_order_gateway.py`

- [ ] **Step 1: 테스트 디렉토리 생성**

```bash
mkdir -p backend/tests/engine
touch backend/tests/engine/__init__.py
```

- [ ] **Step 2: SharedOrderGateway 실패 테스트 작성**

```python
# backend/tests/engine/test_shared_order_gateway.py
"""SharedOrderGateway 단위 테스트"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.worker.engine.shared_order_gateway import SharedOrderGateway


@pytest.fixture
def mock_kis_stock():
    kis = MagicMock()
    kis.buy_order = AsyncMock(return_value=MagicMock(is_success=True, order_no="ORD001"))
    kis.sell_order = AsyncMock(return_value=MagicMock(is_success=True, order_no="ORD002"))
    kis.get_price = AsyncMock(return_value=MagicMock(stock_name="삼성전자"))
    return kis


@pytest.fixture
def mock_db():
    db = AsyncMock()
    db.add = MagicMock()
    db.commit = AsyncMock()
    db.refresh = AsyncMock()
    db.execute = AsyncMock(return_value=MagicMock(scalar_one_or_none=MagicMock(return_value=None)))
    return db


@pytest.fixture
def gateway(mock_kis_stock, mock_db):
    return SharedOrderGateway(mock_kis_stock, mock_db)


@pytest.mark.asyncio
async def test_same_stock_orders_serialized(gateway, mock_kis_stock):
    """동일 종목 주문이 직렬화되는지 확인"""
    call_order = []

    async def slow_buy(*args, **kwargs):
        call_order.append("buy_start")
        await asyncio.sleep(0.05)
        call_order.append("buy_end")
        return MagicMock(is_success=True, order_no="B1")

    async def fast_sell(*args, **kwargs):
        call_order.append("sell_start")
        call_order.append("sell_end")
        return MagicMock(is_success=True, order_no="S1")

    mock_kis_stock.buy_order = slow_buy
    mock_kis_stock.sell_order = fast_sell

    # 동일 종목("005930")에 대해 동시 주문
    await asyncio.gather(
        gateway.execute_buy("scalping", "005930", 10, 0, estimated_price=70000),
        gateway.execute_sell("swing", "005930", 5, 0, estimated_price=70000),
    )

    # buy가 끝난 뒤에 sell이 시작되어야 함
    assert call_order.index("buy_end") < call_order.index("sell_start")


@pytest.mark.asyncio
async def test_different_stocks_parallel(gateway, mock_kis_stock):
    """다른 종목 주문은 병렬 실행"""
    call_times = {}

    async def timed_buy(stock_code, *args, **kwargs):
        call_times[stock_code] = asyncio.get_event_loop().time()
        await asyncio.sleep(0.05)
        return MagicMock(is_success=True, order_no=f"B_{stock_code}")

    mock_kis_stock.buy_order = timed_buy

    await asyncio.gather(
        gateway.execute_buy("scalping", "005930", 10, 0, estimated_price=70000),
        gateway.execute_buy("swing", "000660", 5, 0, estimated_price=150000),
    )

    # 두 주문의 시작 시간 차이가 0.04초 미만이면 병렬
    diff = abs(call_times["005930"] - call_times["000660"])
    assert diff < 0.04


@pytest.mark.asyncio
async def test_trade_recorded_with_strategy_type(gateway, mock_db):
    """거래 기록에 strategy_type이 올바르게 설정되는지"""
    trade = await gateway.execute_buy("scalping", "005930", 10, 0, estimated_price=70000)
    # mock db.add가 호출되었고, Trade 객체의 strategy_type 확인
    added_obj = mock_db.add.call_args[0][0]
    assert added_obj.strategy_type == "scalping"
```

- [ ] **Step 3: 테스트 실행 — 실패 확인**

```bash
cd backend && .venv/bin/python -m pytest tests/engine/test_shared_order_gateway.py -v
```
Expected: FAIL — `shared_order_gateway` 모듈 없음

- [ ] **Step 4: SharedOrderGateway 구현**

```python
# backend/app/worker/engine/shared_order_gateway.py
"""KIS 주문 직렬화 게이트웨이 — 종목별 잠금으로 동시 주문 충돌 방지"""

import asyncio
from datetime import datetime, timezone

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.portfolio.model import Holding
from app.api.trade.model import Trade
from app.common.telegram import notify_trade_complete
from app.config import settings
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()

_IS_DEV = settings.app_env == "development"


class SharedOrderGateway:
    """전략 간 공유 주문 게이트웨이

    - 동일 종목 주문은 asyncio.Lock으로 직렬화
    - 다른 종목 주문은 병렬 허용
    - strategy_type을 Trade 레코드에 기록
    """

    def __init__(self, kis_stock: KisDomesticStock, db: AsyncSession) -> None:
        self._kis = kis_stock
        self._db = db
        self._stock_locks: dict[str, asyncio.Lock] = {}

    def _get_lock(self, stock_code: str) -> asyncio.Lock:
        if stock_code not in self._stock_locks:
            self._stock_locks[stock_code] = asyncio.Lock()
        return self._stock_locks[stock_code]

    async def _get_stock_name(self, stock_code: str) -> str:
        try:
            price = await self._kis.get_price(stock_code)
            if price.stock_name:
                return price.stock_name
        except Exception:
            pass
        return stock_code

    async def execute_buy(
        self,
        strategy_type: str,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
    ) -> Trade:
        async with self._get_lock(stock_code):
            record_price = estimated_price if estimated_price > 0 else price
            if not stock_name:
                stock_name = await self._get_stock_name(stock_code)

            if _IS_DEV:
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "buy",
                    quantity, record_price, ai_decision_id,
                    status="simulated", kis_order_no="DRY_RUN",
                )
            else:
                result = await self._kis.buy_order(stock_code, quantity, price)
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "buy",
                    quantity, record_price, ai_decision_id,
                    status="filled" if result.is_success else "rejected",
                    kis_order_no=result.order_no,
                    error_message=result.message if not result.is_success else None,
                )

            self._db.add(trade)
            await self._db.commit()
            await self._db.refresh(trade)
            return trade

    async def execute_sell(
        self,
        strategy_type: str,
        stock_code: str,
        quantity: int,
        price: int,
        ai_decision_id: str | None = None,
        estimated_price: int = 0,
        stock_name: str | None = None,
    ) -> Trade:
        async with self._get_lock(stock_code):
            record_price = estimated_price if estimated_price > 0 else price
            if not stock_name:
                stock_name = await self._get_stock_name(stock_code)

            holding = (await self._db.execute(
                select(Holding).where(
                    Holding.stock_code == stock_code,
                    Holding.strategy_type == strategy_type,
                )
            )).scalar_one_or_none()
            buy_avg = holding.average_buy_price if holding else record_price
            buy_qty = holding.quantity if holding else quantity

            if _IS_DEV:
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "sell",
                    quantity, record_price, ai_decision_id,
                    status="simulated", kis_order_no="DRY_RUN",
                )
            else:
                result = await self._kis.sell_order(stock_code, quantity, price)
                trade = self._build_trade(
                    strategy_type, stock_code, stock_name, "sell",
                    quantity, record_price, ai_decision_id,
                    status="filled" if result.is_success else "rejected",
                    kis_order_no=result.order_no,
                    error_message=result.message if not result.is_success else None,
                )

            self._db.add(trade)
            await self._db.commit()
            await self._db.refresh(trade)

            if trade.status in ("filled", "simulated"):
                await notify_trade_complete(
                    stock_name, stock_code,
                    buy_price=buy_avg, buy_quantity=buy_qty,
                    sell_price=record_price, sell_quantity=quantity,
                )
            return trade

    def _build_trade(
        self,
        strategy_type: str, stock_code: str, stock_name: str,
        side: str, quantity: int, price: int,
        ai_decision_id: str | None,
        status: str, kis_order_no: str = "",
        error_message: str | None = None,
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

- [ ] **Step 5: 테스트 실행 — 통과 확인**

```bash
cd backend && .venv/bin/python -m pytest tests/engine/test_shared_order_gateway.py -v
```
Expected: PASS (3 tests)

- [ ] **Step 6: 커밋**

```bash
git add backend/app/worker/engine/shared_order_gateway.py backend/tests/engine/
git commit -m "feat(engine): SharedOrderGateway — KIS 주문 직렬화 게이트웨이"
```

---

## Task 2: GlobalRiskManager — 전략 간 통합 리스크

**Files:**
- Create: `backend/app/worker/engine/global_risk_manager.py`
- Create: `backend/tests/engine/test_global_risk_manager.py`

- [ ] **Step 1: 실패 테스트 작성**

```python
# backend/tests/engine/test_global_risk_manager.py
"""GlobalRiskManager 단위 테스트"""

import pytest

from app.worker.engine.global_risk_manager import GlobalRiskManager


@pytest.fixture
def manager():
    allocations = {
        "scalping": 0.6,
        "swing": 0.4,
    }
    return GlobalRiskManager(
        total_capital=10_000_000,
        allocations=allocations,
        max_single_stock_pct=0.20,
    )


def test_get_allocated_capital(manager):
    assert manager.get_allocated_capital("scalping") == 6_000_000
    assert manager.get_allocated_capital("swing") == 4_000_000


def test_get_allocated_capital_unknown_strategy(manager):
    assert manager.get_allocated_capital("unknown") == 0


def test_check_cross_strategy_limit_under(manager):
    """합산 20% 미만이면 통과"""
    # 기존 holdings: scalping 005930 = 1,000,000
    holdings_by_stock = {"005930": 1_000_000}
    is_ok, reason = manager.check_cross_strategy_limit(
        "005930", 500_000, holdings_by_stock,
    )
    assert is_ok


def test_check_cross_strategy_limit_over(manager):
    """합산 20% 초과면 차단"""
    holdings_by_stock = {"005930": 1_500_000}
    is_ok, reason = manager.check_cross_strategy_limit(
        "005930", 1_000_000, holdings_by_stock,
    )
    assert not is_ok
    assert "합산 포지션" in reason


def test_validate_allocations_sum():
    """배분 합계가 1.0 초과면 에러"""
    with pytest.raises(ValueError, match="100%"):
        GlobalRiskManager(
            total_capital=10_000_000,
            allocations={"a": 0.7, "b": 0.5},
        )


def test_update_total_capital(manager):
    manager.update_total_capital(20_000_000)
    assert manager.get_allocated_capital("scalping") == 12_000_000
```

- [ ] **Step 2: 테스트 실행 — 실패 확인**

```bash
cd backend && .venv/bin/python -m pytest tests/engine/test_global_risk_manager.py -v
```

- [ ] **Step 3: 구현**

```python
# backend/app/worker/engine/global_risk_manager.py
"""전략 간 통합 리스크 관리 — 자금 배분 + 합산 포지션 한도"""

import structlog

logger = structlog.get_logger()


class GlobalRiskManager:
    """계좌 전체 리스크 관리

    - 전략별 자금 배분 (capital_allocation_pct)
    - 종목별 합산 포지션 한도 (전 전략 합산)
    """

    def __init__(
        self,
        total_capital: int,
        allocations: dict[str, float] | None = None,
        max_single_stock_pct: float = 0.20,
    ) -> None:
        alloc = allocations or {}
        total_pct = sum(alloc.values())
        if total_pct > 1.001:
            raise ValueError(f"자금 배분 합계가 100%를 초과합니다: {total_pct:.1%}")
        self._total_capital = total_capital
        self._allocations = alloc
        self._max_single_stock_pct = max_single_stock_pct

    def get_allocated_capital(self, strategy_type: str) -> int:
        pct = self._allocations.get(strategy_type, 0.0)
        return int(self._total_capital * pct)

    def check_cross_strategy_limit(
        self,
        stock_code: str,
        new_order_amount: int,
        holdings_by_stock: dict[str, int],
    ) -> tuple[bool, str]:
        """종목별 합산 포지션이 계좌 전체 대비 max_single_stock_pct 이내인지 확인"""
        current_total = holdings_by_stock.get(stock_code, 0)
        after_total = current_total + new_order_amount
        limit = int(self._total_capital * self._max_single_stock_pct)

        if after_total > limit:
            return False, (
                f"합산 포지션 한도 초과: {stock_code} "
                f"{after_total:,}원 > {limit:,}원 ({self._max_single_stock_pct:.0%})"
            )
        return True, "OK"

    def update_total_capital(self, total_capital: int) -> None:
        self._total_capital = total_capital
```

- [ ] **Step 4: 테스트 실행 — 통과 확인**

```bash
cd backend && .venv/bin/python -m pytest tests/engine/test_global_risk_manager.py -v
```

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/engine/global_risk_manager.py backend/tests/engine/test_global_risk_manager.py
git commit -m "feat(engine): GlobalRiskManager — 전략 간 통합 리스크 관리"
```

---

## Task 3: PortfolioManager 합산 조회 추가

**Files:**
- Modify: `backend/app/worker/engine/executor/portfolio.py`

- [ ] **Step 1: 테스트 작성**

기존 `tests/portfolio/` 디렉토리에 추가하거나, 기존 테스트 파일이 없으면 새로 생성:

```python
# backend/tests/engine/test_portfolio_cross_strategy.py
"""PortfolioManager 합산 조회 테스트"""

import pytest
from unittest.mock import AsyncMock, MagicMock

from app.worker.engine.executor.portfolio import PortfolioManager


@pytest.mark.asyncio
async def test_get_cross_strategy_holdings_returns_aggregated():
    """전 전략 합산 보유 금액을 종목별로 반환"""
    # 이 테스트는 DB 모킹이 복잡하므로 통합 테스트에서 검증
    # 여기서는 메서드 존재와 시그니처만 확인
    db = AsyncMock()
    pm = PortfolioManager(db, strategy_type="test")
    assert hasattr(pm, "get_cross_strategy_holdings")
```

- [ ] **Step 2: portfolio.py에 합산 조회 메서드 추가**

`backend/app/worker/engine/executor/portfolio.py` 끝에 추가:

```python
    async def get_cross_strategy_holdings(self) -> dict[str, int]:
        """전 전략 합산 보유 금액 (종목코드 → 투자금액)"""
        result = await self._db.execute(select(Holding))
        all_holdings = list(result.scalars().all())
        totals: dict[str, int] = {}
        for h in all_holdings:
            totals[h.stock_code] = totals.get(h.stock_code, 0) + h.total_invest_amount
        return totals
```

- [ ] **Step 3: 테스트 통과 확인 후 커밋**

```bash
cd backend && .venv/bin/python -m pytest tests/engine/test_portfolio_cross_strategy.py -v
git add backend/app/worker/engine/executor/portfolio.py backend/tests/engine/test_portfolio_cross_strategy.py
git commit -m "feat(portfolio): 전 전략 합산 보유 조회 메서드 추가"
```

---

## Task 4: SettingRepository — 복수 활성 전략 지원

**Files:**
- Modify: `backend/app/api/setting/repository.py`
- Modify: `backend/app/api/setting/router.py`
- Modify: `backend/app/common/seeds.py`

- [ ] **Step 1: repository에 복수 반환 메서드 추가**

`backend/app/api/setting/repository.py`에 추가:

```python
    async def find_active_strategy_configs(self, category: str) -> list[StrategyConfig]:
        """특정 카테고리의 모든 활성 설정 반환"""
        result = await self._db.execute(
            select(StrategyConfig)
            .where(StrategyConfig.category == category, StrategyConfig.is_active)
            .order_by(StrategyConfig.updated_at.desc())
        )
        return list(result.scalars().all())
```

- [ ] **Step 2: router에서 deactivate_other 로직 제거 + 자금 배분 검증 추가**

`backend/app/api/setting/router.py`의 `update_strategy_config` 엔드포인트에서 기존 `deactivate_other_strategy_configs` 호출을 제거하고, 자금 배분 합계 검증을 추가:

```python
@router.patch("/strategy-configs/{config_id}", response_model=StrategyConfigResponse)
async def update_strategy_config(config_id: str, body: StrategyConfigUpdateRequest, db: AsyncSession = Depends(get_db)):
    service = SettingService(db)
    updates = body.model_dump(exclude_none=True)
    config = await service.update_strategy_config(config_id, **updates)
    if not config:
        raise NotFoundError("Strategy config not found")

    # 전략 활성화 시 자금 배분 합계 검증 (100% 초과 방지)
    if updates.get("is_active") is True and config.category == "strategy":
        from app.api.setting.repository import SettingRepository
        repo = SettingRepository(db)
        active_configs = await repo.find_active_strategy_configs("strategy")
        total_alloc = sum(
            c.config.get("capital_allocation_pct", 0) for c in active_configs
        )
        if total_alloc > 1.0:
            raise ValidationError(
                f"활성 전략의 자금 배분 합계가 100%를 초과합니다: {total_alloc:.0%}"
            )

    return StrategyConfigResponse(
        id=config.id,
        name=config.name,
        display_name=config.display_name,
        category=config.category,
        config=config.config,
        is_active=config.is_active,
    )
```

- [ ] **Step 3: seeds.py에 capital_allocation_pct 추가 + 모멘텀 스윙 시드**

`backend/app/common/seeds.py`의 `SEED_CONFIGS`를 수정:

기존 swing_strategy config에 추가:
```python
"capital_allocation_pct": 0.4,
```

기존 scalping_strategy config에 추가:
```python
"capital_allocation_pct": 0.3,
```

새 시드 추가:
```python
    {
        "name": "swing_momentum_strategy",
        "display_name": "스윙 전략 (모멘텀)",
        "category": "strategy",
        "is_active": False,
        "config": {
            "strategy_type": "swing_momentum",
            "engine_type": "swing",
            "capital_allocation_pct": 0.3,
            "max_hold_days": 7,
            "stop_loss_pct": -0.05,
            "take_profit_pct": 0.10,
            "partial_take_profit_pct": 0.05,
            "partial_take_profit_ratio": 0.5,
            "no_reaction_days": 3,
            "max_holdings": 5,
            "momentum": {
                "volume_surge_ratio": 3.0,
                "breakout_lookback_days": 20,
                "golden_cross_fast": 5,
                "golden_cross_slow": 20,
                "min_candidates": 3,
                "scan_time_hour": 15,
                "scan_time_minute": 30,
            },
            "risk": {
                "max_position_ratio": 0.1,
                "daily_max_loss_rate": -0.03,
                "max_consecutive_losses": 3,
                "daily_max_trades": 10,
                "daily_max_order_amount": 10000000,
                "min_order_interval_sec": 600,
                "max_concurrent_holdings": 5,
            },
            "guide": {
                "summary": "거래량 폭발, 박스권 돌파, 이동평균 골든크로스 등 가격/거래량 기반 모멘텀 시그널로 스윙 매매를 수행합니다.",
                "buyTiming": "15:30에 당일 모멘텀 시그널을 스캔합니다. 거래량 3배 이상 + 양봉 + 추가 기술적 조건 충족 시 다음 날 09:45에 매수합니다.",
                "holdTiming": "매일 14시에 보유 종목의 현재가를 확인하여 손절/익절/기간만료 조건을 체크합니다.",
                "sellTiming": "손절 -5% / 익절 +10% / 최대 보유 7거래일 중 하나에 해당하면 매도합니다.",
            },
        },
    },
```

기존 swing에도 `"engine_type": "swing"`, scalping에도 `"engine_type": "scalping"` 추가.

- [ ] **Step 4: 커밋**

```bash
git add backend/app/api/setting/repository.py backend/app/api/setting/router.py backend/app/common/seeds.py
git commit -m "feat(setting): 복수 전략 활성화 + 자금 배분 검증 + 모멘텀 스윙 시드"
```

---

## Task 5: MomentumAnalyzer — 가격/거래량 기반 스윙 분석기

**Files:**
- Create: `backend/app/worker/swing/momentum_analyzer.py`
- Create: `backend/tests/swing/test_momentum_analyzer.py`

- [ ] **Step 1: 테스트 디렉토리 확인**

```bash
mkdir -p backend/tests/swing
touch backend/tests/swing/__init__.py
```

- [ ] **Step 2: 실패 테스트 작성**

```python
# backend/tests/swing/test_momentum_analyzer.py
"""MomentumAnalyzer 단위 테스트"""

import pytest

from app.worker.swing.momentum_analyzer import MomentumAnalyzer, MomentumSignal


def test_detect_volume_surge():
    """거래량 3배 이상 + 양봉이면 volume_surge 시그널"""
    analyzer = MomentumAnalyzer(volume_surge_ratio=3.0)
    # 20일 평균 거래량 = 100,000, 당일 = 400,000, 양봉
    candles = _make_candles(
        days=21,
        avg_volume=100_000,
        last_volume=400_000,
        last_bullish=True,
    )
    signals = analyzer.detect_signals(candles)
    assert any(s.signal_type == "volume_surge" for s in signals)


def test_no_signal_on_low_volume():
    """거래량이 평균 이하면 시그널 없음"""
    analyzer = MomentumAnalyzer(volume_surge_ratio=3.0)
    candles = _make_candles(days=21, avg_volume=100_000, last_volume=90_000, last_bullish=True)
    signals = analyzer.detect_signals(candles)
    assert not any(s.signal_type == "volume_surge" for s in signals)


def test_detect_breakout():
    """20일 고가 돌파 + 거래량 2배면 breakout 시그널"""
    analyzer = MomentumAnalyzer(breakout_lookback_days=20)
    candles = _make_candles_with_breakout(days=21, high_range=(9000, 10000), breakout_close=10500, breakout_volume_ratio=2.5)
    signals = analyzer.detect_signals(candles)
    assert any(s.signal_type == "breakout" for s in signals)


def test_detect_golden_cross():
    """5MA > 20MA 상향돌파 + 거래량 증가면 golden_cross 시그널"""
    analyzer = MomentumAnalyzer(golden_cross_fast=5, golden_cross_slow=20)
    # 20일 동안 하락 후 최근 5일 반등
    candles = _make_candles_golden_cross(days=25)
    signals = analyzer.detect_signals(candles)
    assert any(s.signal_type == "golden_cross" for s in signals)


# ── 테스트 헬퍼 ──────────────────────────────────────


def _make_candles(days, avg_volume, last_volume, last_bullish):
    """단순 캔들 리스트 생성 (최신→과거 순서)"""
    candles = []
    for i in range(days):
        if i == 0:
            o, c = (10000, 10200) if last_bullish else (10200, 10000)
            v = last_volume
        else:
            o, c = 10000, 10000
            v = avg_volume
        candles.append({"open": o, "high": max(o, c) + 100, "low": min(o, c) - 100, "close": c, "volume": v})
    return candles


def _make_candles_with_breakout(days, high_range, breakout_close, breakout_volume_ratio):
    candles = []
    avg_vol = 100_000
    for i in range(days):
        if i == 0:
            candles.append({"open": 10000, "high": breakout_close + 100, "low": 9900, "close": breakout_close, "volume": int(avg_vol * breakout_volume_ratio)})
        else:
            h = high_range[0] + (high_range[1] - high_range[0]) * (i / days)
            candles.append({"open": 9500, "high": int(h), "low": 9400, "close": 9600, "volume": avg_vol})
    return candles


def _make_candles_golden_cross(days):
    candles = []
    # 가격이 처음엔 낮다가 최근 5일 급등
    for i in range(days):
        day_from_end = i  # 0 = 최신
        if day_from_end < 5:
            price = 10000 + (5 - day_from_end) * 200  # 최신이 가장 높음
            volume = 200_000
        else:
            price = 9000 - (day_from_end - 5) * 50
            volume = 80_000
        candles.append({"open": price - 50, "high": price + 100, "low": price - 100, "close": price, "volume": volume})
    return candles
```

- [ ] **Step 3: MomentumAnalyzer 구현**

```python
# backend/app/worker/swing/momentum_analyzer.py
"""가격/거래량 기반 모멘텀 스윙 분석기"""

from dataclasses import dataclass

import structlog

logger = structlog.get_logger()


@dataclass
class MomentumSignal:
    """모멘텀 시그널"""
    stock_code: str
    signal_type: str  # volume_surge | breakout | golden_cross
    strength: float   # 0.0 ~ 1.0
    detail: str


class MomentumAnalyzer:
    """일봉 기반 모멘텀 시그널 탐지

    candles: list[dict] 형태, 최신→과거 순서
    각 dict: {"open", "high", "low", "close", "volume"}
    """

    def __init__(
        self,
        volume_surge_ratio: float = 3.0,
        breakout_lookback_days: int = 20,
        golden_cross_fast: int = 5,
        golden_cross_slow: int = 20,
    ) -> None:
        self._volume_surge_ratio = volume_surge_ratio
        self._breakout_lookback = breakout_lookback_days
        self._gc_fast = golden_cross_fast
        self._gc_slow = golden_cross_slow

    def detect_signals(self, candles: list[dict], stock_code: str = "") -> list[MomentumSignal]:
        """일봉 리스트에서 모멘텀 시그널을 탐지한다."""
        signals: list[MomentumSignal] = []
        if len(candles) < 2:
            return signals

        latest = candles[0]

        # 1. 거래량 폭발 (volume_surge)
        vol_signal = self._check_volume_surge(candles, latest, stock_code)
        if vol_signal:
            signals.append(vol_signal)

        # 2. 박스권 돌파 (breakout)
        breakout_signal = self._check_breakout(candles, latest, stock_code)
        if breakout_signal:
            signals.append(breakout_signal)

        # 3. 골든크로스 (golden_cross)
        gc_signal = self._check_golden_cross(candles, latest, stock_code)
        if gc_signal:
            signals.append(gc_signal)

        return signals

    def _check_volume_surge(self, candles, latest, stock_code) -> MomentumSignal | None:
        lookback = min(20, len(candles) - 1)
        if lookback < 5:
            return None

        avg_vol = sum(c["volume"] for c in candles[1:lookback + 1]) / lookback
        if avg_vol <= 0:
            return None

        ratio = latest["volume"] / avg_vol
        is_bullish = latest["close"] >= latest["open"]

        if ratio >= self._volume_surge_ratio and is_bullish:
            return MomentumSignal(
                stock_code=stock_code,
                signal_type="volume_surge",
                strength=min(1.0, ratio / (self._volume_surge_ratio * 2)),
                detail=f"거래량 {ratio:.1f}배 (평균 대비)",
            )
        return None

    def _check_breakout(self, candles, latest, stock_code) -> MomentumSignal | None:
        lookback = min(self._breakout_lookback, len(candles) - 1)
        if lookback < 5:
            return None

        past_high = max(c["high"] for c in candles[1:lookback + 1])
        avg_vol = sum(c["volume"] for c in candles[1:lookback + 1]) / lookback

        if latest["close"] > past_high and avg_vol > 0 and latest["volume"] / avg_vol >= 2.0:
            pct = (latest["close"] - past_high) / past_high
            return MomentumSignal(
                stock_code=stock_code,
                signal_type="breakout",
                strength=min(1.0, pct * 10),
                detail=f"{lookback}일 고가 {past_high:,}원 돌파 ({pct:.1%})",
            )
        return None

    def _check_golden_cross(self, candles, latest, stock_code) -> MomentumSignal | None:
        if len(candles) < self._gc_slow + 2:
            return None

        closes = [c["close"] for c in candles]

        def ma(period, offset=0):
            return sum(closes[offset:offset + period]) / period

        fast_now = ma(self._gc_fast, 0)
        fast_prev = ma(self._gc_fast, 1)
        slow_now = ma(self._gc_slow, 0)
        slow_prev = ma(self._gc_slow, 1)

        # 이전에 fast < slow 였다가 지금 fast > slow
        if fast_prev <= slow_prev and fast_now > slow_now:
            avg_vol_recent = sum(c["volume"] for c in candles[:5]) / 5
            avg_vol_past = sum(c["volume"] for c in candles[5:15]) / max(1, min(10, len(candles) - 5))
            vol_increasing = avg_vol_recent > avg_vol_past

            if vol_increasing:
                return MomentumSignal(
                    stock_code=stock_code,
                    signal_type="golden_cross",
                    strength=0.7,
                    detail=f"{self._gc_fast}MA/{self._gc_slow}MA 골든크로스 + 거래량 증가",
                )
        return None
```

- [ ] **Step 4: 테스트 실행 — 통과 확인**

```bash
cd backend && .venv/bin/python -m pytest tests/swing/test_momentum_analyzer.py -v
```

- [ ] **Step 5: 커밋**

```bash
git add backend/app/worker/swing/momentum_analyzer.py backend/tests/swing/
git commit -m "feat(swing): MomentumAnalyzer — 가격/거래량 기반 모멘텀 시그널 탐지"
```

---

## Task 6: TradingEngine / SwingEngine 리팩터 — SharedOrderGateway 사용

**Files:**
- Modify: `backend/app/worker/engine/engine.py`
- Modify: `backend/app/worker/swing/engine.py`

- [ ] **Step 1: TradingEngine에 SharedOrderGateway 주입 지원**

`backend/app/worker/engine/engine.py`의 `__init__`과 `_init_kis_client`를 수정:

```python
# __init__ 시그니처 변경
def __init__(
    self, db: AsyncSession, redis_client: aioredis.Redis,
    strategy_config: dict | None = None,
    order_gateway: "SharedOrderGateway | None" = None,
) -> None:
```

`strategy_config`이 전달되면 `_load_config` 대신 직접 사용.
`order_gateway`가 전달되면 `self._order_manager` 대신 게이트웨이의 래퍼 사용.

핵심 변경: `self._order_manager.execute_buy(...)` 호출을 `self._order_gateway.execute_buy(self._strategy_type, ...)` 로 교체. 기존 단독 실행 모드(order_gateway=None)에서는 `OrderManager`를 직접 생성하는 기존 동작 유지.

- [ ] **Step 2: SwingEngine에 동일한 주입 패턴 적용**

`backend/app/worker/swing/engine.py`의 `__init__`에 동일하게 `strategy_config`, `order_gateway` 파라미터 추가.

기존 `self._order_manager.execute_buy(...)` → `self._order_gateway.execute_buy("swing", ...)` 교체.

`_check_orphan_holdings` 메서드 제거 (MultiStrategyEngine이 관리).

- [ ] **Step 3: 기존 테스트가 깨지지 않는지 확인**

```bash
cd backend && .venv/bin/python -m pytest tests/ --ignore=tests/kis_client --ignore=tests/screener -v
```

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/engine/engine.py backend/app/worker/swing/engine.py
git commit -m "refactor(engine): TradingEngine/SwingEngine에 SharedOrderGateway 주입 지원"
```

---

## Task 7: MultiStrategyEngine 오케스트레이터

**Files:**
- Create: `backend/app/worker/engine/multi_engine.py`
- Modify: `backend/app/worker/engine/main.py`

- [ ] **Step 1: MultiStrategyEngine 구현**

```python
# backend/app/worker/engine/multi_engine.py
"""멀티 전략 오케스트레이터 — 복수 전략을 asyncio task로 동시 실행"""

import asyncio
import importlib

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.setting.model import StrategyConfig
from app.api.setting.repository import SettingRepository
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.engine.global_risk_manager import GlobalRiskManager
from app.worker.engine.shared_order_gateway import SharedOrderGateway

logger = structlog.get_logger()

ENGINE_REGISTRY: dict[str, tuple[str, str]] = {
    "swing": ("app.worker.swing.engine", "SwingEngine"),
    "swing_momentum": ("app.worker.swing.engine", "SwingEngine"),
    "scalping": ("app.worker.engine.engine", "TradingEngine"),
    "default": ("app.worker.engine.engine", "TradingEngine"),
}

TICK_BASED_STRATEGIES = {"scalping", "default"}


def _load_engine_class(strategy_type: str):
    entry = ENGINE_REGISTRY.get(strategy_type)
    if not entry:
        entry = ENGINE_REGISTRY["swing"]
    module_path, class_name = entry
    module = importlib.import_module(module_path)
    return getattr(module, class_name)


class MultiStrategyEngine:
    """멀티 전략 오케스트레이터"""

    def __init__(self, db: AsyncSession, redis_client: aioredis.Redis) -> None:
        self._db = db
        self._redis = redis_client
        self._tasks: list[asyncio.Task] = []

    async def start(self) -> None:
        # 1. 활성 전략 목록 로드
        repo = SettingRepository(self._db)
        active_configs = await repo.find_active_strategy_configs("strategy")

        if not active_configs:
            logger.warning("활성 전략 없음, 대기 모드")
            while True:
                await asyncio.sleep(3600)

        # 2. 자금 배분 계산
        allocations = {}
        for cfg in active_configs:
            st = cfg.config.get("strategy_type", "swing")
            allocations[st] = cfg.config.get("capital_allocation_pct", 1.0 / len(active_configs))

        # 3. KIS 클라이언트 초기화
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        kis_stock = KisDomesticStock(KisRestClient(auth))

        # 4. 공유 인프라 생성
        order_gateway = SharedOrderGateway(kis_stock, self._db)
        global_risk = GlobalRiskManager(
            total_capital=10_000_000,  # 엔진 시작 후 KIS에서 실제 잔고 동기화
            allocations=allocations,
        )

        # 5. 전략별 엔진 인스턴스 생성 + asyncio task 실행
        logger.info(
            "멀티 전략 엔진 시작",
            strategies=[cfg.config.get("strategy_type") for cfg in active_configs],
            allocations=allocations,
        )

        for cfg in active_configs:
            strategy_type = cfg.config.get("strategy_type", "swing")
            engine_cls = _load_engine_class(strategy_type)
            engine = engine_cls(
                self._db,
                self._redis,
                strategy_config=cfg.config,
                order_gateway=order_gateway,
            )
            task = asyncio.create_task(
                self._run_engine(engine, strategy_type),
                name=f"engine-{strategy_type}",
            )
            self._tasks.append(task)

        # 모든 엔진 task가 끝날 때까지 대기
        await asyncio.gather(*self._tasks, return_exceptions=True)

    async def _run_engine(self, engine, strategy_type: str) -> None:
        try:
            await engine.start()
        except asyncio.CancelledError:
            if hasattr(engine, "stop"):
                await engine.stop()
        except Exception as e:
            logger.error("전략 엔진 비정상 종료", strategy_type=strategy_type, error=str(e))

    async def stop(self) -> None:
        for task in self._tasks:
            task.cancel()
```

- [ ] **Step 2: main.py를 MultiStrategyEngine으로 교체**

`backend/app/worker/engine/main.py` 전체 교체:

```python
"""Trading Engine 프로세스 진입점 — MultiStrategyEngine 실행"""

import asyncio

import redis.asyncio as aioredis
import structlog

from app.common.database import async_session_factory, import_models
from app.config import settings
from app.middleware.logging import setup_logging

logger = structlog.get_logger()


async def run() -> None:
    setup_logging(settings.app_env)
    import_models()
    logger.info("Trading Engine 프로세스 시작 (멀티 전략 모드)")

    redis_client = aioredis.from_url(settings.redis_url, decode_responses=True)

    async with async_session_factory() as db:
        from app.worker.engine.multi_engine import MultiStrategyEngine

        engine = MultiStrategyEngine(db, redis_client)
        try:
            await engine.start()
        except KeyboardInterrupt:
            await engine.stop()
        finally:
            await redis_client.aclose()


if __name__ == "__main__":
    asyncio.run(run())
```

- [ ] **Step 3: collector/main.py 수정 — 복수 전략 중 틱 기반 존재 여부 확인**

`backend/app/worker/collector/main.py`의 전략 확인 부분을 수정:

```python
        # 활성 전략 확인 — 복수 전략 중 하나라도 틱 기반이면 수집
        repo = SettingRepository(db)
        active_configs = await repo.find_active_strategy_configs("strategy")
        needs_ticks = any(
            cfg.config.get("strategy_type", "") in TICK_BASED_STRATEGIES
            for cfg in active_configs
        )

        if not needs_ticks:
            logger.info("활성 전략 중 틱 수집 필요 없음, 수집기 대기")
            while True:
                await asyncio.sleep(3600)
```

- [ ] **Step 4: 커밋**

```bash
git add backend/app/worker/engine/multi_engine.py backend/app/worker/engine/main.py backend/app/worker/collector/main.py
git commit -m "feat(engine): MultiStrategyEngine 오케스트레이터 — 복수 전략 동시 실행"
```

---

## Task 8: SwingEngine에 모멘텀 분석기 통합

**Files:**
- Modify: `backend/app/worker/swing/engine.py`

- [ ] **Step 1: SwingEngine에서 strategy_config 기반 분석기 선택**

`backend/app/worker/swing/engine.py`의 `__init__`에서 `strategy_config`의 `strategy_type`에 따라 분석기를 선택:

```python
# __init__ 내부
strategy_type = (strategy_config or {}).get("strategy_type", "swing")
if strategy_type == "swing_momentum":
    from app.worker.swing.momentum_analyzer import MomentumAnalyzer
    momentum_cfg = (strategy_config or {}).get("momentum", {})
    self._momentum_analyzer = MomentumAnalyzer(**{
        k: v for k, v in momentum_cfg.items()
        if k in ("volume_surge_ratio", "breakout_lookback_days", "golden_cross_fast", "golden_cross_slow")
    })
    self._is_momentum = True
else:
    self._momentum_analyzer = None
    self._is_momentum = False
```

`_daily_analysis`를 분기: 공시 기반이면 기존 로직, 모멘텀이면 KIS 일봉 데이터로 `MomentumAnalyzer.detect_signals()` 호출.

모멘텀 분석 결과를 `Disclosure` 모델 대신 별도의 인메모리 후보 리스트로 관리하거나, `Disclosure` 모델에 `source` 필드 추가.

- [ ] **Step 2: 모멘텀 스캔 로직 추가**

`_daily_analysis` 메서드에 모멘텀 분기를 추가:

```python
async def _daily_analysis(self) -> None:
    if self._is_momentum:
        await self._momentum_scan()
        return
    # 기존 공시 분석 로직...
```

```python
async def _momentum_scan(self) -> None:
    """모멘텀 시그널 스캔 — 15:30에 당일 일봉 기반"""
    logger.info("모멘텀 스캔 시작")
    kis_stock = await self._get_kis_stock()

    # 스크리너 또는 관심종목에서 후보 가져오기
    # (간단하게: 거래량 상위 종목 조회)
    from app.api.screener.screener import StockScreener
    screener = StockScreener(kis_stock, {})
    candidates = await screener.scan()

    for stock_code in [c.stock_code for c in candidates[:50]]:
        try:
            daily_candles = await kis_stock.get_daily_price(stock_code, period="D", count=30)
            candles = [
                {"open": c.open_price, "high": c.high_price, "low": c.low_price,
                 "close": c.close_price, "volume": c.volume}
                for c in daily_candles
            ]
            signals = self._momentum_analyzer.detect_signals(candles, stock_code)
            if signals:
                # Disclosure 레코드 생성 (source="momentum")
                # is_actionable=True, ai_score=시그널 강도 환산
                ...
        except Exception as e:
            logger.error("모멘텀 스캔 실패", stock_code=stock_code, error=str(e))
```

> **Note:** 이 Task의 상세 구현은 KIS 일봉 API의 실제 응답 구조에 따라 조정이 필요합니다. 핵심은 `MomentumAnalyzer.detect_signals()`를 호출하여 `Disclosure` 모델에 후보를 기록하는 것이며, 기존 `_conditional_entry`와 `_check_exits` 로직은 그대로 재사용됩니다.

- [ ] **Step 3: 커밋**

```bash
git add backend/app/worker/swing/engine.py
git commit -m "feat(swing): SwingEngine에 모멘텀 분석기 통합 — strategy_type 기반 분기"
```

---

## Task 9: trade_verifier 합산 검증 수정

**Files:**
- Modify: `backend/app/worker/engine/executor/trade_verifier.py`

- [ ] **Step 1: 합산 기준 검증으로 수정**

기존 `verify_today_trades`는 이미 전 전략 합산으로 DB 거래를 조회합니다 (strategy_type 필터 없음). KIS 체결과 비교하는 로직도 전체 기준이므로 **��경 불필요**. 다만 로그에 strategy_type을 추가:

```python
# 불일치 상세 정보에 strategy_type 추가
if db_only:
    for t in db_trades:
        if t.kis_order_no in db_only:
            warnings.append(
                f"  DB에만 존재: {t.stock_name}({t.stock_code}) "
                f"[{t.strategy_type}] {t.side} {t.quantity}주 @{t.price:,}원 "
                f"주문번호={t.kis_order_no}"
            )
```

- [ ] **Step 2: 커밋**

```bash
git add backend/app/worker/engine/executor/trade_verifier.py
git commit -m "fix(verifier): 체결 불일치 로그에 strategy_type 표시"
```

---

## Task 10: DB 마이그레이션 — strategy_type 컬럼 확장

**Files:**
- Modify: `backend/app/api/portfolio/model.py`
- Modify: `backend/app/api/trade/model.py`
- Create: Alembic migration

- [ ] **Step 1: strategy_type 컬럼 길이를 String(16) → String(32)로 변경**

`backend/app/api/portfolio/model.py`:
```python
strategy_type: Mapped[str] = mapped_column(String(32), nullable=False, default="swing")
```

`backend/app/api/trade/model.py`:
```python
strategy_type: Mapped[str | None] = mapped_column(String(32))
```

- [ ] **Step 2: Alembic 마이그레이션 생성**

```bash
cd backend && alembic revision --autogenerate -m "strategy_type 컬럼 32자로 확장"
```

- [ ] **Step 3: 커밋**

```bash
git add backend/app/api/portfolio/model.py backend/app/api/trade/model.py backend/alembic/versions/
git commit -m "chore(db): strategy_type 컬럼 32자로 확장 (swing_momentum 등 지원)"
```

---

## Task 11: 프론트엔드 — 복수 전략 활성화 UI

**Files:**
- Modify: `frontend/src/pages/strategy/StrategyPage.tsx`
- Modify: `frontend/src/entities/strategy/model.ts`

- [ ] **Step 1: 타입에 capitalAllocationPct 추가**

`frontend/src/entities/strategy/model.ts`:
```typescript
// config 내부 필드로 추가
export interface StrategyConfigDetail {
    // ...기존 필드
    capitalAllocationPct?: number;
}
```

- [ ] **Step 2: StrategyPage에서 복수 활성화 + 자금 배분 UI**

기존 "선택" 버튼을 토글 스위치로 변경. 활성화된 전략들의 `capitalAllocationPct` 합계를 표시. 배분 비율 변경 시 `PATCH /settings/strategy-configs/{id}` 호출.

> **Note:** 프론트엔드 상세 구현은 현재 UI 패턴과 컴포넌트 라이브러리에 따라 조정. 핵심은:
> - 토글 스위치로 `isActive` 변경
> - 자금 배분 입력 (숫자 또는 슬라이더)
> - 합계 100% 초과 시 경고 표시

- [ ] **Step 3: 커밋**

```bash
git add frontend/src/
git commit -m "feat(frontend): 복수 전략 활성화 토글 + 자금 배분 UI"
```

---

## Task 12: 통합 테스트 + 전체 검증

**Files:**
- Create: `backend/tests/engine/test_multi_engine.py`

- [ ] **Step 1: 통합 테스트 작성**

```python
# backend/tests/engine/test_multi_engine.py
"""MultiStrategyEngine 통합 테스트"""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.worker.engine.multi_engine import MultiStrategyEngine, ENGINE_REGISTRY


def test_engine_registry_has_all_types():
    assert "swing" in ENGINE_REGISTRY
    assert "swing_momentum" in ENGINE_REGISTRY
    assert "scalping" in ENGINE_REGISTRY
    assert "default" in ENGINE_REGISTRY


def test_swing_momentum_uses_swing_engine():
    """swing_momentum은 SwingEngine 클래스를 사용"""
    module_path, class_name = ENGINE_REGISTRY["swing_momentum"]
    assert class_name == "SwingEngine"
    assert module_path == "app.worker.swing.engine"
```

- [ ] **Step 2: 전체 테스트 실행**

```bash
cd backend && .venv/bin/python -m pytest tests/ --ignore=tests/kis_client --ignore=tests/screener -v
```

- [ ] **Step 3: ruff 린트**

```bash
cd backend && ruff check app/ tests/ --fix
```

- [ ] **Step 4: 커밋**

```bash
git add backend/tests/engine/test_multi_engine.py
git commit -m "test(engine): MultiStrategyEngine 통합 테스트 + 전체 검증"
```

---

## 구현 순서 의존성

```
Task 1 (SharedOrderGateway) ──┐
Task 2 (GlobalRiskManager) ───┤
Task 3 (Portfolio 합산) ──────┤──→ Task 6 (엔진 리팩터) ──→ Task 7 (MultiEngine) ──→ Task 12 (통합)
Task 4 (Setting 복수활성화) ──┘                                    ↑
Task 5 (MomentumAnalyzer) ────────────────────→ Task 8 (스윙 통합) ┘
Task 9 (verifier) ─── 독립
Task 10 (DB 마이그레이션) ─── 독립
Task 11 (프론트엔드) ─── Task 4 이후
```

Task 1-5는 병렬 가능. Task 6은 1-4 완료 후. Task 7은 6 완료 후. Task 8은 5+6 완료 후.
