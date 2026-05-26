"""Ma20PullbackScanService 단위 테스트 — 경량 초기화·설정 전파만 검증."""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.worker.trading.strategy.swing.ma20_pullback_scan_service import (
    Ma20PullbackScanService,
)


@pytest.mark.asyncio
async def test_scan_universe_limit_initialization():
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()
    strategy_config = {
        "scan_universe_limit": 100,
        "ma20_pullback": {"ma20_tolerance": 0.02, "vol_ratio_min": 1.3},
    }
    service = Ma20PullbackScanService(db, redis_client, strategy_config)
    assert service._scan_universe_limit == 100


@pytest.mark.asyncio
async def test_scan_universe_limit_default():
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()
    service = Ma20PullbackScanService(db, redis_client, {})
    # 기본값: KOSPI 대형주 100 (백테스트와 동일)
    assert service._scan_universe_limit == 100


@pytest.mark.asyncio
async def test_scorer_params_from_config():
    """ma20_pullback 섹션의 파라미터가 Scorer에 전달된다."""
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()
    strategy_config = {
        "ma20_pullback": {
            "ma20_tolerance": 0.025,
            "vol_ratio_min": 1.5,
            "near_52w_low_factor": 1.05,
        },
    }
    service = Ma20PullbackScanService(db, redis_client, strategy_config)
    assert service._scorer._tol == 0.025
    assert service._scorer._vol_min == 1.5
    assert service._scorer._near_low_factor == 1.05


@pytest.mark.asyncio
async def test_get_change_rank_uses_scan_universe_limit():
    """마스터 로드 실패 → fallback에서 scan_universe_limit으로 KIS 순위 조회."""
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()
    strategy_config = {
        "scan_universe_limit": 150,
        "min_ma20_pullback_score": 30,
    }
    service = Ma20PullbackScanService(db, redis_client, strategy_config)

    mock_kis = AsyncMock()
    mock_kis.get_change_rank = AsyncMock(return_value=[])
    mock_kis.get_volume_rank = AsyncMock(return_value=[])
    mock_kis.get_daily_price = AsyncMock(return_value=[])

    with patch("app.domains.setting.repositories.SettingRepository") as mock_repo_cls:
        mock_repo = AsyncMock()
        mock_repo.find_config_id_by_strategy_type = AsyncMock(return_value=1)
        mock_repo_cls.return_value = mock_repo
        with patch(
            "app.worker.trading.strategy.swing.ma20_pullback_scan_service.get_trading_mode",
            new_callable=AsyncMock,
        ) as mock_mode:
            mock_mode.return_value = "real"
            with patch(
                "app.worker.trading.strategy.swing.ma20_pullback_scan_service.load_stock_master",
                new_callable=AsyncMock,
                side_effect=RuntimeError("master unavailable"),
            ):
                with patch.object(service, "_get_kis_stock", return_value=mock_kis):
                    await service.run()

    calls = mock_kis.get_change_rank.call_args_list
    assert len(calls) >= 1
    assert calls[0].kwargs["count"] == 150
