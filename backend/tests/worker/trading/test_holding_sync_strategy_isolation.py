"""HoldingSync 단일 전략 평단 보존 테스트.

배경(2026-05-27 396500): breakout이 종가에 산 종목(4주@50,190)에 scalping이 추가
매수(6주@52,900)하면 KIS 잔고는 종목 단위 혼합 평단(10주@51,816)으로 보인다.
scalping holding 반영 전(또는 race로) sync가 단일 breakout holding에 그 KIS 평단을
덮어써서 전략별 평단이 오염되던 문제.

단일 창구 가정 + 정제된 규칙:
- 수량이 KIS와 일치 → 다른 전략 추가분 없음(혼합/race 아님) → 실 체결가(KIS 평단) 보정 허용
- 수량 불일치 → 다른 전략 holding 미반영 가능 → 내부 평단·수량 보존(KIS로 안 덮음)
- 종목명은 항상 동기화
"""

from types import SimpleNamespace
from unittest.mock import MagicMock

from app.worker.trading.executor.holding_sync import HoldingSync


def _sync() -> HoldingSync:
    return HoldingSync(MagicMock(), redis_client=None)


def _holding(qty: int, avg: int, name: str = "TIGER 반도체TOP10", st: str = "breakout"):
    return SimpleNamespace(
        stock_code="396500",
        strategy_type=st,
        quantity=qty,
        average_buy_price=avg,
        stock_name=name,
    )


def _item(qty: int, avg: int, name: str = "TIGER 반도체TOP10"):
    return SimpleNamespace(quantity=qty, average_price=avg, stock_name=name)


class TestSyncSingleHoldingMetadata:
    def test_mixed_avg_not_overwritten_on_quantity_mismatch(self):
        """수량 불일치(혼합/race 가능) → KIS 혼합 평단으로 덮지 않고 내부 평단·수량 보존 (핵심)."""
        sync = _sync()
        h = _holding(qty=4, avg=50190)  # breakout 내부 평단
        item = _item(qty=10, avg=51816)  # KIS 종목 단위 혼합 평단

        changed = sync._sync_single_holding_metadata(h, item)

        assert h.average_buy_price == 50190  # 혼합 평단으로 안 덮음
        assert h.quantity == 4  # 내부 수량 보존
        assert changed == 0

    def test_avg_corrected_on_quantity_match(self):
        """수량 일치 → 혼합 아님 → 실 체결가(KIS 평단) 보정 허용 (unconfirmed→filled)."""
        sync = _sync()
        h = _holding(qty=10, avg=52000)  # unconfirmed 추정가
        item = _item(qty=10, avg=51900)  # KIS 실 체결 평단

        changed = sync._sync_single_holding_metadata(h, item)

        assert h.average_buy_price == 51900  # 수량 일치 시 보정
        assert h.quantity == 10
        assert changed == 1

    def test_stock_name_is_synced(self):
        """종목명은 항상 KIS 값으로 동기화."""
        sync = _sync()
        h = _holding(qty=4, avg=50190, name="구명칭")
        item = _item(qty=4, avg=50190, name="TIGER 반도체TOP10")

        changed = sync._sync_single_holding_metadata(h, item)

        assert h.stock_name == "TIGER 반도체TOP10"
        assert changed == 1

    def test_no_change_when_all_match(self):
        """수량·평단·이름 모두 일치 → 변경 0."""
        sync = _sync()
        h = _holding(qty=10, avg=50190, name="동일")
        item = _item(qty=10, avg=50190, name="동일")

        changed = sync._sync_single_holding_metadata(h, item)

        assert changed == 0
        assert h.average_buy_price == 50190

    def test_empty_kis_name_keeps_existing(self):
        """KIS 종목명이 비어 있으면 기존 이름 유지."""
        sync = _sync()
        h = _holding(qty=4, avg=50190, name="기존명")
        item = _item(qty=4, avg=50190, name="")

        changed = sync._sync_single_holding_metadata(h, item)

        assert h.stock_name == "기존명"
        assert changed == 0
