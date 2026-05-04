"""PriceMomentumFilter 테스트 — min_price / max_price / max_tick_size_pct 게이트."""

from app.domains.screener.filters.price_momentum import PriceMomentumFilter
from app.external.kis.models import RankItem


def _item(stock_code: str, price: int, change_rate: float = 5.0) -> RankItem:
    return RankItem(
        stock_code=stock_code,
        stock_name=f"테스트{stock_code}",
        current_price=price,
        change_rate=change_rate,
        volume=100000,
    )


class TestMinPrice:
    def test_blocks_below_min_price(self):
        f = PriceMomentumFilter(min_price=3000)
        assert f.passes(_item("012800", 1800)) is False

    def test_allows_above_min_price(self):
        f = PriceMomentumFilter(min_price=3000)
        assert f.passes(_item("018880", 4860)) is True

    def test_disabled_when_zero(self):
        f = PriceMomentumFilter(min_price=0)
        assert f.passes(_item("012800", 1800)) is True


class TestMaxTickSizePct:
    """KRX 호가단위 비율(tick/price) 차단."""

    def test_blocks_50000_with_100won_tick(self):
        """50,000원 + 100원 호가 = 0.20% → 0.20% 임계 차단."""
        f = PriceMomentumFilter(max_tick_size_pct=0.002)
        assert f.passes(_item("000001", 50000)) is False

    def test_blocks_5000_with_10won_tick(self):
        """5,000원 + 10원 호가 = 0.20% → 차단."""
        f = PriceMomentumFilter(max_tick_size_pct=0.002)
        assert f.passes(_item("000002", 5000)) is False

    def test_blocks_2000_with_5won_tick(self):
        """2,000원 + 5원 호가 = 0.25% → 차단."""
        f = PriceMomentumFilter(max_tick_size_pct=0.002)
        assert f.passes(_item("000003", 2000)) is False

    def test_blocks_200000_with_500won_tick(self):
        """200,000원 + 500원 호가 = 0.25% → 차단."""
        f = PriceMomentumFilter(max_tick_size_pct=0.002)
        assert f.passes(_item("000004", 200000)) is False

    def test_allows_67000_with_100won_tick(self):
        """67,000원 + 100원 호가 = 0.149% < 0.20% → 통과."""
        f = PriceMomentumFilter(max_tick_size_pct=0.002)
        assert f.passes(_item("000005", 67000)) is True

    def test_allows_1800_with_1won_tick(self):
        """1,800원 + 1원 호가 = 0.056% < 0.20% → tick_pct 만으로는 통과.

        실 운영에선 min_price=3000 으로 별도 차단됨 (이중 보호). 본 테스트는
        max_tick_size_pct 단독 거동만 검증.
        """
        f = PriceMomentumFilter(max_tick_size_pct=0.002)
        assert f.passes(_item("012800", 1800)) is True

    def test_disabled_when_zero(self):
        """max_tick_size_pct=0 (기본) — 호가비율 게이트 비활성."""
        f = PriceMomentumFilter(max_tick_size_pct=0.0)
        assert f.passes(_item("000001", 50000)) is True

    def test_strict_threshold_0_15(self):
        """0.15% 임계는 더 엄격 — 67000원(0.149%) 통과, 60000원(0.167%) 차단."""
        f = PriceMomentumFilter(max_tick_size_pct=0.0015)
        assert f.passes(_item("000005", 67000)) is True
        assert f.passes(_item("000006", 60000)) is False


class TestDualProtection:
    """min_price + max_tick_size_pct 이중 보호 (실 운영 설정)."""

    def test_low_price_blocked_by_min_price(self):
        """1,800원: 1원호가(0.056%) tick_pct 통과하지만 min_price=3000 차단."""
        f = PriceMomentumFilter(min_price=3000, max_tick_size_pct=0.002)
        assert f.passes(_item("012800", 1800)) is False

    def test_boundary_jump_blocked_by_tick_pct(self):
        """50,000원: min_price=3000 통과하지만 max_tick_size_pct=0.20% 차단."""
        f = PriceMomentumFilter(min_price=3000, max_tick_size_pct=0.002)
        assert f.passes(_item("000001", 50000)) is False

    def test_clean_passes_both(self):
        """4,860원: 둘 다 통과 (한온시스템 같은 양호 종목)."""
        f = PriceMomentumFilter(min_price=3000, max_tick_size_pct=0.002)
        assert f.passes(_item("018880", 4860)) is True
