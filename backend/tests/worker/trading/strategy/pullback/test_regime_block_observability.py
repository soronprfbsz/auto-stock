"""레짐 게이트 차단 시 후보별 entry_rejected 기록 (관측성).

배치 전체가 레짐 게이트로 막혀도, 대표후보마다 scan_detail(entry_rejected)에
차단 사유를 남겨야 UI에서 "왜 미매수"가 보인다. 이 기록이 없던 것이
대원전선(006340) '조용한 증발'의 원인이었다.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.worker.trading.strategy.pullback.engine import PullbackEngine


def _engine():
    return PullbackEngine(
        db=MagicMock(),
        redis_client=MagicMock(),
        strategy_config={
            "strategy_type": "pullback",
            "scanner": {"regime_us_gate_enabled": True, "regime_us_threshold": 0.0},
        },
    )


def _cands():
    return [
        SimpleNamespace(stock_code="006340", stock_name="대원전선", score=85.0, detail=""),
        SimpleNamespace(stock_code="475150", stock_name="키스트론", score=70.0, detail=""),
    ]


@pytest.mark.asyncio
async def test_regime_block_records_entry_rejected_per_candidate():
    engine = _engine()
    engine._restore_candidates_from_db = AsyncMock(return_value=_cands())
    engine._record_entry_detail = AsyncMock()
    engine._capital_manager = MagicMock()
    engine._capital_manager.allocate_batch = AsyncMock()

    with patch(
        "app.common.market.regime.us_regime_blocks_entry",
        AsyncMock(return_value=(True, -0.00193)),
    ):
        await engine._closing_price_entry()

    # 후보 2건 모두 entry_rejected 로 기록
    assert engine._record_entry_detail.await_count == 2
    for call in engine._record_entry_detail.await_args_list:
        assert call.args[1] == "entry_rejected"
        assert "regime_us_block" in call.kwargs["block_reason"]
        assert "SPX" in call.kwargs["block_reason"]

    # 매수 배분 단계로 넘어가지 않았다 (조기 return)
    engine._capital_manager.allocate_batch.assert_not_awaited()


@pytest.mark.asyncio
async def test_regime_pass_does_not_record_block():
    """게이트 통과 시에는 차단 기록 없이 정상 진입 흐름으로 진행한다."""
    engine = _engine()
    engine._restore_candidates_from_db = AsyncMock(return_value=[])  # 이후 '후보 없음'에서 종료
    engine._record_entry_detail = AsyncMock()
    engine._get_kis_stock = AsyncMock(return_value=MagicMock())

    fake_provider = MagicMock()
    fake_provider.fetch = AsyncMock(return_value=MagicMock(kospi_change_pct=0.1, kosdaq_change_pct=0.1))

    with (
        patch(
            "app.common.market.regime.us_regime_blocks_entry",
            AsyncMock(return_value=(False, 0.005)),
        ),
        patch("app.common.market.index_session.IndexSessionProvider", return_value=fake_provider),
    ):
        await engine._closing_price_entry()

    # 통과 시 차단 기록 없음 (후보 0이라 '매수 후보 없음'에서 정상 종료)
    engine._record_entry_detail.assert_not_awaited()
