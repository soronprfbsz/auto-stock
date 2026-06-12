"""KIS 동기화 시 전략별 평단 격리(멀티 전략 종목 평단 오염 방지) 단위 테스트.

CR홀딩스 사례: daytrading 194주 당일 청산 후 swing 51주만 남아 KIS 수량과 일치하나,
KIS 계좌 평단(혼합 4771)이 swing 실매수가(4745)를 오염시켰다. skip_avg_sync로 방지.
"""

from types import SimpleNamespace

from app.worker.trading.executor.holding_sync import HoldingSync


def _sync():
    return HoldingSync(db=None, redis_client=None)


def _holding(qty=51, avg=4745, name="CR홀딩스", strategy="swing_ma20_pullback"):
    return SimpleNamespace(
        quantity=qty, average_buy_price=avg, stock_name=name, strategy_type=strategy, stock_code="000480"
    )


def _item(qty=51, avg=4771, name="CR홀딩스"):
    return SimpleNamespace(quantity=qty, average_price=avg, stock_name=name)


class TestSyncSingleHoldingMetadata:
    def test_single_strategy_qty_match_corrects_avg_from_kis(self):
        # 멀티 전략 아님(skip=False) + 수량 일치 → KIS 평단으로 보정(슬리피지 보정)
        h = _holding()
        changed = _sync()._sync_single_holding_metadata(h, _item(), skip_avg_sync=False)
        assert h.average_buy_price == 4771
        assert changed == 1

    def test_multi_strategy_qty_match_preserves_internal_avg(self):
        # 멀티 전략(skip=True) + 수량 일치 → KIS 혼합 평단 무시, 내부 평단 보존(핵심 수정)
        h = _holding(avg=4745)
        changed = _sync()._sync_single_holding_metadata(h, _item(avg=4771), skip_avg_sync=True)
        assert h.average_buy_price == 4745
        assert changed == 0

    def test_qty_mismatch_preserves_avg_regardless(self):
        # 수량 불일치면 skip 여부와 무관하게 평단 보존
        h = _holding(qty=51, avg=4745)
        changed = _sync()._sync_single_holding_metadata(h, _item(qty=245, avg=4771), skip_avg_sync=False)
        assert h.average_buy_price == 4745
        assert changed == 0

    def test_stock_name_always_synced_even_when_skipping_avg(self):
        # 종목명은 멀티 전략이어도 항상 동기화
        h = _holding(name="", avg=4745)
        changed = _sync()._sync_single_holding_metadata(h, _item(name="CR홀딩스", avg=4771), skip_avg_sync=True)
        assert h.stock_name == "CR홀딩스"
        assert h.average_buy_price == 4745  # 평단은 보존
        assert changed == 1  # 이름 변경만 카운트

    def test_no_change_when_avg_already_matches(self):
        h = _holding(avg=4771)
        changed = _sync()._sync_single_holding_metadata(h, _item(avg=4771), skip_avg_sync=False)
        assert changed == 0
