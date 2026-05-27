"""CapitalManager 단위 테스트"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor.capital_manager import CapitalManager


@pytest.fixture
def mock_kis():
    kis = AsyncMock()
    balance = MagicMock()
    balance.deposit = 10_000_000  # 예수금 1000만원 (initialize 용)
    balance.d2_settlement_amount = 10_000_000  # progressive 1차 폴백
    kis.get_balance.return_value = balance
    kis.get_orderable_cash.return_value = 10_000_000  # 주문가능금액 1000만원 (progressive 기본 소스)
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
        await cm.reserve("scalping", 500_000)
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
        assert cm.get_allocated_capital("scalping") == 2_500_000
        assert cm.get_allocated_capital("swing") == 1_000_000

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
        await cm.reserve("scalping", 1_000_000)
        assert cm.get_remaining_capital("scalping") == 1_500_000

    @pytest.mark.asyncio
    async def test_increases_after_release(self, cm):
        await cm.initialize()
        await cm.reserve("scalping", 1_000_000)
        await cm.release("scalping", 500_000)
        assert cm.get_remaining_capital("scalping") == 2_000_000


class TestCalculateQuantity:
    @pytest.mark.asyncio
    async def test_normal_calculation(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("scalping", current_price=50_000, position_ratio=0.2)
        assert qty == 10

    @pytest.mark.asyncio
    async def test_returns_zero_when_insufficient(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("swing", current_price=100_000, position_ratio=0.05)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_reflects_reserve(self, cm):
        await cm.initialize()
        await cm.reserve("scalping", 2_500_000)
        qty = cm.calculate_quantity("scalping", current_price=50_000, position_ratio=0.2)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_high_price_stock(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("scalping", current_price=1_000_000, position_ratio=0.2)
        assert qty == 0

    @pytest.mark.asyncio
    async def test_low_price_stock(self, cm):
        await cm.initialize()
        qty = cm.calculate_quantity("scalping", current_price=500, position_ratio=0.2)
        assert qty == 1000


class TestCalculateQuantityByTier:
    """Tier 기반 수량 계산 (scalping)"""

    @pytest.mark.asyncio
    async def test_max_tier_uses_50_percent(self, cm):
        """max tier: 배분금의 50% 사용"""
        await cm.initialize()
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="max")
        assert qty == 25

    @pytest.mark.asyncio
    async def test_base_tier_uses_35_percent(self, cm):
        """base tier: 배분금의 35% 사용"""
        await cm.initialize()
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="base")
        assert qty == 17

    @pytest.mark.asyncio
    async def test_min_tier_uses_25_percent(self, cm):
        """min tier: 배분금의 25% 사용"""
        await cm.initialize()
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="min")
        assert qty == 12

    @pytest.mark.asyncio
    async def test_default_to_min_for_unknown_tier(self, cm):
        await cm.initialize()
        qty_unknown = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="unknown")
        qty_min = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="min")
        assert qty_unknown == qty_min

    @pytest.mark.asyncio
    async def test_none_tier_defaults_to_min(self, cm):
        await cm.initialize()
        qty_none = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier=None)
        qty_min = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="min")
        assert qty_none == qty_min

    @pytest.mark.asyncio
    async def test_tier_respects_reserve(self, cm):
        """reserve된 금액은 tier 계산에 반영"""
        await cm.initialize()
        await cm.reserve("scalping", 2_000_000)
        qty = cm.calculate_quantity_by_tier("scalping", current_price=50_000, signal_tier="max")
        # 남은 금액: 500,000, max=50%=250,000, 250,000 / 50,000 = 5주
        assert qty == 5


class TestCalculateQuantityProgressive:
    """매수 직전 KIS 주문가능금액 재조회 × 할당 비율 — 체결로 가용금이 줄며 점진 감소"""

    @pytest.mark.asyncio
    async def test_first_buy_uses_live_orderable_pct(self, cm):
        """첫 매수: 현재 주문가능금액 × 할당 비율 (1000만 × 25% → 2,500,000)"""
        await cm.initialize()
        qty, allocation = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        assert allocation == 2_500_000
        assert qty == 250

    @pytest.mark.asyncio
    async def test_reflects_intraday_orderable_change(self, cm, mock_kis):
        """장중 주문가능금액 변동 즉시 반영 — 시작 시 1000만이었어도 매수 시점에 600만이면 600만 기준."""
        await cm.initialize()
        mock_kis.get_orderable_cash.return_value = 6_000_000
        _, allocation = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        assert allocation == 1_500_000  # 600만 × 25%

    @pytest.mark.asyncio
    async def test_progressive_decay_as_orderable_shrinks(self, cm, mock_kis):
        """매수 체결로 주문가능금액이 줄면 다음 투입액도 감소 (progressive)."""
        await cm.initialize()
        mock_kis.get_orderable_cash.side_effect = [10_000_000, 7_500_000, 5_625_000]
        qty1, alloc1 = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        qty2, alloc2 = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        qty3, alloc3 = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        assert alloc1 == 2_500_000
        assert alloc2 == 1_875_000
        assert alloc3 == 1_406_250
        assert qty1 > qty2 > qty3

    @pytest.mark.asyncio
    async def test_user_scenario_500m_orderable_10pct(self, mock_kis):
        """사용자 시나리오: 주문가능 500만, 데이트레이딩 10% 할당 → 매번 50만"""
        mock_kis.get_orderable_cash.return_value = 5_000_000
        balance = MagicMock(deposit=5_000_000, d2_settlement_amount=5_000_000)
        mock_kis.get_balance.return_value = balance
        cm = CapitalManager(kis_client=mock_kis, allocations={"daytrading": 0.10})
        await cm.initialize()
        _, allocation = await cm.calculate_quantity_progressive("daytrading", current_price=10_000)
        assert allocation == 500_000

    @pytest.mark.asyncio
    async def test_falls_back_to_d2_settlement_when_orderable_fails(self, cm, mock_kis):
        """get_orderable_cash 실패 시 d2_settlement_amount 폴백."""
        await cm.initialize()
        mock_kis.get_orderable_cash.side_effect = RuntimeError("psbl down")
        # d2_settlement_amount = 10_000_000 (fixture 기본값)
        _, allocation = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        assert allocation == 2_500_000

    @pytest.mark.asyncio
    async def test_falls_back_to_snapshot_when_both_apis_fail(self, cm, mock_kis):
        """orderable·balance 둘 다 실패하면 시작 스냅샷으로 폴백."""
        await cm.initialize()
        mock_kis.get_orderable_cash.side_effect = RuntimeError("psbl down")
        mock_kis.get_balance.side_effect = RuntimeError("balance down")
        _, allocation = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        assert allocation == 2_500_000  # 폴백: (1000만 − 0) × 25%

    @pytest.mark.asyncio
    async def test_returns_zero_when_allocation_below_price(self, cm, mock_kis):
        """할당액이 주가보다 작으면 0주"""
        mock_kis.get_orderable_cash.return_value = 2_000
        await cm.initialize()
        qty, allocation = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        assert qty == 0
        assert allocation == 500  # 2000 × 0.25 (price 미만)

    @pytest.mark.asyncio
    async def test_zero_price_returns_zero(self, cm):
        await cm.initialize()
        qty, allocation = await cm.calculate_quantity_progressive("scalping", current_price=0)
        assert qty == 0
        assert allocation == 0

    @pytest.mark.asyncio
    async def test_unknown_strategy_returns_zero(self, cm):
        await cm.initialize()
        qty, allocation = await cm.calculate_quantity_progressive("unknown", current_price=10_000)
        assert qty == 0
        assert allocation == 0

    @pytest.mark.asyncio
    async def test_zero_orderable_falls_back_to_d2(self, cm, mock_kis):
        """주문가능금액이 0이면 d2_settlement_amount로 폴백한다."""
        mock_kis.get_orderable_cash.return_value = 0
        await cm.initialize()
        qty, allocation = await cm.calculate_quantity_progressive("scalping", current_price=10_000)
        # d2 = 10_000_000 (fixture)
        assert allocation == 2_500_000
        assert qty == 250


class TestReserveRelease:
    @pytest.mark.asyncio
    async def test_reserve_accumulates(self, cm):
        await cm.initialize()
        await cm.reserve("scalping", 100_000)
        await cm.reserve("scalping", 200_000)
        assert cm.get_remaining_capital("scalping") == 2_200_000

    @pytest.mark.asyncio
    async def test_release_does_not_go_below_zero(self, cm):
        await cm.initialize()
        await cm.release("scalping", 9_999_999)
        assert cm.get_remaining_capital("scalping") == cm.get_allocated_capital("scalping")


class TestTryReserve:
    """원자적 사전 예약 — race 방어용"""

    @pytest.mark.asyncio
    async def test_returns_true_and_decreases_remaining(self, cm):
        await cm.initialize()
        ok = await cm.try_reserve("scalping", 500_000)
        assert ok is True
        assert cm.get_remaining_capital("scalping") == 2_000_000

    @pytest.mark.asyncio
    async def test_returns_false_when_insufficient(self, cm):
        await cm.initialize()
        ok = await cm.try_reserve("scalping", 3_000_000)
        assert ok is False
        # 거절된 경우 _used 변화 없음
        assert cm.get_remaining_capital("scalping") == 2_500_000

    @pytest.mark.asyncio
    async def test_zero_amount_succeeds(self, cm):
        await cm.initialize()
        ok = await cm.try_reserve("scalping", 0)
        assert ok is True
        assert cm.get_remaining_capital("scalping") == 2_500_000

    @pytest.mark.asyncio
    async def test_negative_amount_succeeds_no_change(self, cm):
        await cm.initialize()
        ok = await cm.try_reserve("scalping", -100)
        assert ok is True
        assert cm.get_remaining_capital("scalping") == 2_500_000

    @pytest.mark.asyncio
    async def test_concurrent_try_reserve_no_overdraw(self, cm):
        """동시 사전 예약 시 합계는 배분 한도를 초과하지 않는다.

        과거 동기 reserve 는 잔여 확인과 차감이 분리되어 race 발생 시
        가용 자본을 초과한 차감이 가능했다. try_reserve 는 lock 보호
        + 원자적 확인+차감으로 이를 차단한다.
        """
        await cm.initialize()
        # scalping 배분: 2_500_000
        # 1_500_000 짜리 5건 동시 시도 — 가능한 최대는 1건 (성공: 1, 실패: 4)
        results = await asyncio.gather(*(cm.try_reserve("scalping", 1_500_000) for _ in range(5)))
        success = sum(1 for r in results if r)
        assert success == 1
        # 합계가 배분 한도를 초과하지 않는다
        assert cm.get_remaining_capital("scalping") >= 0
        assert cm.get_remaining_capital("scalping") == 2_500_000 - 1_500_000

    @pytest.mark.asyncio
    async def test_concurrent_try_reserve_fits_exactly(self, cm):
        """배분 한도에 딱 맞게 동시 예약하면 모두 성공한다."""
        await cm.initialize()
        # scalping 배분: 2_500_000
        # 500_000 짜리 5건 = 정확히 2_500_000
        results = await asyncio.gather(*(cm.try_reserve("scalping", 500_000) for _ in range(5)))
        assert all(results)
        assert cm.get_remaining_capital("scalping") == 0

    @pytest.mark.asyncio
    async def test_concurrent_try_reserve_across_strategies_independent(self, cm):
        """전략별 배분은 독립적으로 잠긴다."""
        await cm.initialize()
        results = await asyncio.gather(
            cm.try_reserve("scalping", 2_500_000),  # scalping 100%
            cm.try_reserve("swing", 1_000_000),  # swing 100%
            cm.try_reserve("pullback", 1_000_000),  # pullback 100%
        )
        assert all(results)
        assert cm.get_remaining_capital("scalping") == 0
        assert cm.get_remaining_capital("swing") == 0
        assert cm.get_remaining_capital("pullback") == 0


class TestAllocateBatch:
    """후보 종목별 자본 분배 — 라이브 주문가능금액 × 비율을 점수 가중 분배.

    예수금 스냅샷이 아닌 매수 직전 주문가능금액(get_orderable_cash)을 기준으로 삼아
    daytrading/scalping 의 progressive 사이징과 통일한다. _live_allocated 에 예산을
    캐시해 get_allocated_capital / try_reserve 가 동일 기준을 보도록 한다.
    """

    @pytest.mark.asyncio
    async def test_distributes_full_budget_from_orderable(self, cm):
        """주문가능 1000만 × scalping 0.25 = 2,500,000 을 후보에 분배."""
        await cm.initialize()
        result = await cm.allocate_batch("scalping", [("A", 0.5), ("B", 0.5)])
        assert result == {"A": 1_250_000, "B": 1_250_000}

    @pytest.mark.asyncio
    async def test_sources_from_live_orderable_not_deposit(self, cm, mock_kis):
        """핵심 수정: 배분 기준은 예수금 스냅샷이 아니라 매수 직전 라이브 주문가능금액.

        시작 예수금 1000만이어도 배분 시점 주문가능 600만이면 600만 기준으로 분배한다.
        """
        await cm.initialize()  # deposit 1000만 스냅샷
        mock_kis.get_orderable_cash.return_value = 6_000_000
        result = await cm.allocate_batch("scalping", [("A", 0.4), ("B", 0.6)])
        # 예산 600만 × 0.25 = 1,500,000 → 0.4/0.6 분배
        assert result == {"A": 600_000, "B": 900_000}

    @pytest.mark.asyncio
    async def test_prior_used_does_not_shrink_budget(self, cm):
        """라이브 통일: 직전 _used(예약)는 예산을 깎지 않고 리셋된다.

        라이브 주문가능금액이 이미 체결분을 반영하므로 used 차감은 중복 계산이다.
        """
        await cm.initialize()
        await cm.reserve("scalping", 1_500_000)  # 구 모델이면 잔여 100만으로 축소됐을 것
        result = await cm.allocate_batch("scalping", [("A", 0.5), ("B", 0.5)])
        # 주문가능 1000만 × 0.25 = 2,500,000 (used 무시·리셋)
        assert result == {"A": 1_250_000, "B": 1_250_000}
        # _used 는 0 으로 리셋되어 분배 전액이 다시 예약 가능
        assert cm.get_remaining_capital("scalping") == 2_500_000

    @pytest.mark.asyncio
    async def test_sets_live_allocated_for_get_allocated_capital(self, cm, mock_kis):
        """allocate 후 get_allocated_capital 은 라이브 예산을 반환한다 (예수금 아님)."""
        await cm.initialize()
        mock_kis.get_orderable_cash.return_value = 6_000_000
        await cm.allocate_batch("scalping", [("A", 1.0)])
        # 예수금 기준이면 2,500,000 이지만 라이브 예산은 1,500,000
        assert cm.get_allocated_capital("scalping") == 1_500_000

    @pytest.mark.asyncio
    async def test_returns_zero_when_orderable_zero(self, cm, mock_kis):
        """주문가능금액·d2 모두 0 이면 예산 0 → 모두 0 분배."""
        await cm.initialize()
        mock_kis.get_orderable_cash.return_value = 0
        mock_kis.get_balance.return_value.d2_settlement_amount = 0
        result = await cm.allocate_batch("scalping", [("A", 0.5), ("B", 0.5)])
        assert result == {"A": 0, "B": 0}

    @pytest.mark.asyncio
    async def test_single_candidate_gets_full_budget(self, cm):
        """단일 후보 — 예산 전액 할당. 주문가능 1000만 × 0.25 = 2,500,000."""
        await cm.initialize()
        result = await cm.allocate_batch("scalping", [("A", 0.3)])
        assert result["A"] == 2_500_000

    @pytest.mark.asyncio
    async def test_zero_weights_fallback_to_equal_split(self, cm):
        """모든 가중치가 0이면 균등 분배 (예산 기준). 2,500,000 / 3."""
        await cm.initialize()
        result = await cm.allocate_batch("scalping", [("A", 0.0), ("B", 0.0), ("C", 0.0)])
        assert result == {"A": 833_333, "B": 833_333, "C": 833_333}

    @pytest.mark.asyncio
    async def test_allocations_sum_does_not_exceed_budget(self, cm):
        """분배 합계는 예산을 초과하지 않는다 (반올림 손실은 허용)."""
        await cm.initialize()
        result = await cm.allocate_batch("scalping", [("A", 0.3), ("B", 0.3), ("C", 0.4)])
        total = sum(result.values())
        assert total <= 2_500_000
        assert total >= 2_500_000 - 3  # 정수 반올림 손실 허용

    @pytest.mark.asyncio
    async def test_subsequent_reserve_after_allocate_succeeds(self, cm):
        """allocate_batch 결과를 try_reserve 로 잡을 때 모두 성공해야 일관."""
        await cm.initialize()
        result = await cm.allocate_batch("scalping", [("A", 0.5), ("B", 0.5)])
        # 분배: 각 1,250,000 — 라이브 예산(2,500,000) 안에서 모두 try_reserve 가능
        ok_a = await cm.try_reserve("scalping", result["A"])
        ok_b = await cm.try_reserve("scalping", result["B"])
        assert ok_a is True
        assert ok_b is True

    @pytest.mark.asyncio
    async def test_falls_back_to_snapshot_when_apis_fail(self, cm, mock_kis):
        """주문가능·잔고 조회 둘 다 실패하면 시작 스냅샷(예수금)으로 폴백 분배."""
        await cm.initialize()
        mock_kis.get_orderable_cash.side_effect = RuntimeError("psbl down")
        mock_kis.get_balance.side_effect = RuntimeError("balance down")
        result = await cm.allocate_batch("scalping", [("A", 0.5), ("B", 0.5)])
        # 폴백: (1000만 − 0) × 0.25 = 2,500,000
        assert result == {"A": 1_250_000, "B": 1_250_000}

    @pytest.mark.asyncio
    async def test_empty_candidates_returns_empty(self, cm):
        await cm.initialize()
        result = await cm.allocate_batch("scalping", [])
        assert result == {}


class TestConcurrentReserveRelease:
    @pytest.mark.asyncio
    async def test_concurrent_reserve_release_consistent(self, cm):
        """reserve/release 가 lock 으로 보호되어 합계가 일관된다."""
        await cm.initialize()
        await cm.reserve("scalping", 2_500_000)
        # 100건 reserve(+1000) + 100건 release(-1000) → 순효과 0
        ops = []
        for _ in range(100):
            ops.append(cm.reserve("scalping", 1_000))
            ops.append(cm.release("scalping", 1_000))
        await asyncio.gather(*ops)
        # 결과적으로 처음 reserve 한 2_500_000 이 그대로 남아있다
        assert cm.get_remaining_capital("scalping") == 0
