"""CapitalManager 단위 테스트"""

import asyncio
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor.capital_manager import CapitalManager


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
