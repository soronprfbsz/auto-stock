"""전략 엔진 공통 베이스 (Phase 1a)

5개 전략 엔진 (scalping / swing / daytrading / pullback / closing_price) 이
공통으로 반복하던 초기화/KIS 설정/매도 pending 관리/주문 gateway 래핑 패턴을
추출한 추상 베이스 클래스를 제공한다.

추출 기준:
- 5개 엔진 중 3개 이상에서 거의 동일하게 반복되는 기계적 메서드만 포함.
- 전략별 스캔/진입/청산 비즈니스 로직은 일절 포함하지 않는다.
- `start()` 는 전략별 run loop 차이가 커서 `@abstractmethod` 로만 선언한다.

서브클래스 필수 책임:
- `start()` 구현
- `_load_config()` 구현 (각 엔진 고유 설정 스키마 파싱)
- 초기화 시 `super().__init__(...)` 호출
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from typing import Any

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.trading.core.defaults import KIS_SELL_PENDING_TIMEOUT_SEC
from app.worker.trading.executor.order_manager import OrderManager
from app.worker.trading.executor.portfolio import PortfolioManager

logger = structlog.get_logger()


class EngineBase(ABC):
    """모든 전략 엔진이 상속하는 추상 베이스 클래스.

    공통 필드:
        _db: 엔진 전용 AsyncSession (MultiStrategyEngine 에서 분리 주입)
        _redis: Redis 클라이언트 (Pub/Sub, 스트림, 모드 플래그 공유용)
        _injected_config: 외부에서 주입된 전략 config dict (MultiStrategyEngine 경유)
        _order_gateway: 멀티 엔진 공용 주문 gateway (None 이면 _order_manager 사용)
        _capital_manager: 전략별 예수금 배분 매니저 (선택)
        _strategy_type: 문자열 식별자 (예: "scalping", "swing_rsi_momentum")
        _portfolio: PortfolioManager — 보유 종목/평단/총자산 조회
        _order_manager: gateway 미주입 환경에서 사용하는 OrderManager
        _is_running: start/stop 라이프사이클 플래그
        _trading_mode: "real" | "mock" (KIS 초기화 시 설정)
        _kis_stock: KIS 국내주식 REST 클라이언트
        _sell_pending: 매도 주문 KIS 확인 대기 (중복 매도 방지)
    """

    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict | None = None,
        order_gateway: Any | None = None,
        capital_manager: Any | None = None,
        default_strategy_type: str = "default",
    ) -> None:
        """공통 초기화.

        Args:
            db: 비동기 DB 세션 (엔진 전용)
            redis_client: 공용 Redis 클라이언트
            strategy_config: MultiStrategyEngine 에서 주입되는 전략 설정 dict
            order_gateway: 멀티 엔진 공용 주문 gateway. None 이면 자체 OrderManager 사용.
            capital_manager: 예수금 배분 매니저 (선택)
            default_strategy_type: strategy_config 에 strategy_type 이 없을 때 사용할 기본값
        """
        self._db = db
        self._redis = redis_client
        self._injected_config = strategy_config
        self._order_gateway = order_gateway
        self._capital_manager = capital_manager

        self._strategy_type: str = (strategy_config or {}).get("strategy_type", default_strategy_type)

        self._portfolio = PortfolioManager(db, strategy_type=self._strategy_type)
        self._order_manager: OrderManager | None = None

        self._is_running: bool = False
        self._trading_mode: str = "mock"
        self._kis_stock: KisDomesticStock | None = None

        # 매도 주문 KIS 체결 확인 대기 (중복 매도 방지)
        self._sell_pending: dict[str, float] = {}

    # ─── 라이프사이클 ─────────────────────────────────────────────

    @abstractmethod
    async def start(self) -> None:
        """엔진 메인 루프. 전략별 run loop 는 서브클래스에서 구현."""
        raise NotImplementedError

    async def stop(self) -> None:
        """엔진 정지 — run loop 가 다음 tick 에서 빠져나가도록 플래그 해제."""
        self._is_running = False

    # ─── KIS 초기화 ───────────────────────────────────────────────

    async def _init_kis(self) -> None:
        """Redis 에서 거래 모드를 읽어 KIS 클라이언트/OrderManager 를 초기화한다.

        - `self._trading_mode` 갱신
        - `self._portfolio._trading_mode` 동기화
        - `self._kis_stock` 생성
        - `order_gateway` 미주입 시 `self._order_manager` 생성
        """
        mode = await get_trading_mode(self._redis)
        self._trading_mode = mode
        # PortfolioManager 는 공개 setter 가 없어 직접 설정 (기존 엔진 관례 유지)
        self._portfolio._trading_mode = mode

        auth = KisAuth(redis_client=self._redis, mode=mode)
        rest_client = KisRestClient(auth)
        self._kis_stock = KisDomesticStock(rest_client)

        if not self._order_gateway:
            self._order_manager = OrderManager(
                self._kis_stock,
                self._db,
                strategy_type=self._strategy_type,
                trading_mode=mode,
            )
        logger.info(
            "KIS 클라이언트 초기화",
            mode=mode,
            strategy=self._strategy_type,
        )

    async def _get_kis_stock(self) -> KisDomesticStock:
        """현재 trading_mode 기준으로 새로운 KisDomesticStock 인스턴스를 생성.

        주로 스캐너처럼 짧게 쓰고 버리는 용도에서 사용 (swing/pullback/closing_price 관례).
        """
        auth = KisAuth(redis_client=self._redis, mode=self._trading_mode)
        return KisDomesticStock(KisRestClient(auth))

    # ─── 설정 로드 ────────────────────────────────────────────────

    @abstractmethod
    async def _load_config(self) -> None:
        """DB 또는 injected_config 에서 전략 설정을 로드한다.

        전략별 필드가 크게 달라 베이스에서 강제할 수 없다.
        각 엔진은 필요하면 `_parse_common_position_sizing()` 등의 헬퍼를 활용한다.
        """
        raise NotImplementedError

    def _parse_common_position_sizing(
        self,
        config: dict | None,
        *,
        default_min: float = 0.25,
        default_base: float = 0.35,
        default_max: float = 0.50,
        default_tier_max: int = 80,
        default_tier_base: int = 50,
    ) -> None:
        """config 의 `position_sizing` 블록을 공통 필드에 반영.

        5개 엔진 모두 `position_sizing` 에서 min_ratio / base_ratio / max_ratio /
        tier_max_threshold / tier_base_threshold 를 동일한 방식으로 읽는다.
        베이스 클래스에서 기본값만 세팅하고, 필요 시 서브클래스가 호출해 덮어쓴다.
        """
        ps = (config or {}).get("position_sizing", {}) or {}
        self._ps_min_ratio: float = ps.get("min_ratio", default_min)
        self._ps_base_ratio: float = ps.get("base_ratio", default_base)
        self._ps_max_ratio: float = ps.get("max_ratio", default_max)
        self._ps_tier_max_threshold: int = ps.get("tier_max_threshold", default_tier_max)
        self._ps_tier_base_threshold: int = ps.get("tier_base_threshold", default_tier_base)

    # ─── 주문 gateway 래퍼 ────────────────────────────────────────

    async def _execute_buy(self, stock_code: str, quantity: int, price: int, **kwargs: Any) -> Any:
        """매수 주문 — order_gateway 가 있으면 gateway 경유, 아니면 OrderManager 직접 호출."""
        if self._order_gateway:
            return await self._order_gateway.execute_buy(self._strategy_type, stock_code, quantity, price, **kwargs)
        if self._order_manager is None:
            raise RuntimeError("OrderManager 미초기화 — _init_kis() 를 먼저 호출하세요")
        return await self._order_manager.execute_buy(stock_code, quantity, price, **kwargs)

    async def _execute_sell(self, stock_code: str, quantity: int, price: int, **kwargs: Any) -> Any:
        """매도 주문 — order_gateway 가 있으면 gateway 경유, 아니면 OrderManager 직접 호출."""
        if self._order_gateway:
            return await self._order_gateway.execute_sell(self._strategy_type, stock_code, quantity, price, **kwargs)
        if self._order_manager is None:
            raise RuntimeError("OrderManager 미초기화 — _init_kis() 를 먼저 호출하세요")
        return await self._order_manager.execute_sell(stock_code, quantity, price, **kwargs)

    # ─── 매도 pending 관리 (중복 매도 방지) ──────────────────────

    def _is_sell_pending(self, stock_code: str) -> bool:
        """해당 종목에 KIS 체결 확인 대기 중인 매도 주문이 있으면 True.

        타임아웃을 넘긴 pending 은 자동 정리한다.
        """
        ts = self._sell_pending.get(stock_code)
        if ts is None:
            return False
        if time.monotonic() - ts > KIS_SELL_PENDING_TIMEOUT_SEC:
            self._sell_pending.pop(stock_code, None)
            return False
        return True

    def _mark_sell_pending(self, stock_code: str) -> None:
        """매도 주문 전송 직후 pending 으로 표시. 잔고 sync 후 자연 해제된다."""
        self._sell_pending[stock_code] = time.monotonic()

    def _clear_sell_pending(self, stock_code: str) -> None:
        """명시적으로 pending 상태를 해제 (외부 sync 로 이미 반영된 경우)."""
        self._sell_pending.pop(stock_code, None)
