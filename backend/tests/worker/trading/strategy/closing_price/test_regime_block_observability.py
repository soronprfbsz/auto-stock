"""레짐 게이트 차단 시 후보별 entry_rejected 기록 (closing_price/breakout 엔진).

pullback 과 동일한 관측성 보완 — breakout(=closing_price 엔진)도 배치 전체가 막힐 때
후보별 차단 사유를 남긴다. closing_price 엔진은 모듈 record_entry_detail 을 직접 쓴다.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.worker.trading.strategy.closing_price.engine import ClosingPriceEngine


def _engine():
    return ClosingPriceEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config={
            "strategy_type": "breakout",
            "scanner": {"regime_us_gate_enabled": True, "regime_us_threshold": 0.0},
        },
    )


@pytest.mark.asyncio
async def test_regime_block_records_entry_rejected_per_candidate():
    engine = _engine()
    cands = [
        SimpleNamespace(stock_code="005930", stock_name="삼성전자", score=90.0, detail=""),
        SimpleNamespace(stock_code="000660", stock_name="SK하이닉스", score=80.0, detail=""),
    ]
    engine._restore_candidates_from_db = AsyncMock(return_value=cands)
    engine._capital_manager = MagicMock()
    engine._capital_manager.allocate_batch = AsyncMock()

    rec = AsyncMock()
    with (
        patch(
            "app.common.market.regime.us_regime_blocks_entry",
            AsyncMock(return_value=(True, -0.0101)),
        ),
        patch("app.common.logging.scan_detail_logger.record_entry_detail", rec),
    ):
        await engine._closing_price_entry()

    assert rec.await_count == 2
    for call in rec.await_args_list:
        assert call.kwargs["phase"] == "entry_rejected"
        assert "regime_us_block" in call.kwargs["block_reason"]
    engine._capital_manager.allocate_batch.assert_not_awaited()
