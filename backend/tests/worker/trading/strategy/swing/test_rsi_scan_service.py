"""RsiMomentumScanService 단위 테스트"""

from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.worker.trading.strategy.swing.rsi_scan_service import RsiMomentumScanService


@pytest.mark.asyncio
async def test_scan_universe_limit_initialization():
    """scan_universe_limit 설정값이 초기화되는지 검증"""
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()

    # scan_universe_limit = 200으로 설정
    strategy_config = {
        "scan_universe_limit": 200,
        "rsi_momentum": {
            "rsi_threshold": 32.0,
            "min_3m_performance": -0.05,
        },
    }

    service = RsiMomentumScanService(db, redis_client, strategy_config)

    assert service._scan_universe_limit == 200, "scan_universe_limit이 설정값으로 초기화되어야 함"


@pytest.mark.asyncio
async def test_scan_universe_limit_default():
    """scan_universe_limit이 없을 때 기본값 300 사용"""
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()

    strategy_config = {
        "rsi_momentum": {
            "rsi_threshold": 32.0,
            "min_3m_performance": -0.05,
        },
    }

    service = RsiMomentumScanService(db, redis_client, strategy_config)

    assert service._scan_universe_limit == 300, "기본값 300이 사용되어야 함"


@pytest.mark.asyncio
async def test_get_change_rank_uses_scan_universe_limit():
    """run() 메서드에서 get_change_rank() 호출 시 scan_universe_limit 사용"""
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()

    strategy_config = {
        "scan_universe_limit": 240,
        "min_rsi_momentum_score": 30,
        "rsi_momentum": {
            "rsi_threshold": 32.0,
            "min_3m_performance": -0.05,
        },
    }

    service = RsiMomentumScanService(db, redis_client, strategy_config)

    # KIS API 모킹
    mock_kis_stock = AsyncMock()
    mock_kis_stock.get_change_rank = AsyncMock(return_value=[])
    mock_kis_stock.get_volume_rank = AsyncMock(return_value=[])
    mock_kis_stock.get_daily_price = AsyncMock(return_value=[])

    # 리포지토리 모킹
    with patch("app.domains.setting.repositories.SettingRepository") as mock_repo_cls:
        mock_repo = AsyncMock()
        mock_repo.find_config_id_by_strategy_type = AsyncMock(return_value=1)
        mock_repo_cls.return_value = mock_repo

        # get_trading_mode 모킹
        with patch(
            "app.worker.trading.strategy.swing.rsi_scan_service.get_trading_mode", new_callable=AsyncMock
        ) as mock_mode:
            mock_mode.return_value = "real"

            # 마스터 로드 실패시켜 등락률/거래량 순위 fallback 경로로 진입
            with patch(
                "app.worker.trading.strategy.swing.rsi_scan_service.load_stock_master",
                new_callable=AsyncMock,
                side_effect=RuntimeError("master unavailable"),
            ):
                with patch.object(service, "_get_kis_stock", return_value=mock_kis_stock):
                    await service.run()

    # get_change_rank가 설정값(240)으로 호출되었는지 검증
    calls = mock_kis_stock.get_change_rank.call_args_list
    assert len(calls) >= 2, "get_change_rank가 최소 2번 호출되어야 함 (상위, 하위)"

    # 첫 번째 호출 (is_upper=True): count=240
    assert calls[0].kwargs["count"] == 240, f"첫 번째 호출에서 count=240 기대, 실제: {calls[0]}"
    assert calls[0].kwargs["is_upper"] is True

    # 두 번째 호출 (is_upper=False): count=240
    assert calls[1].kwargs["count"] == 240, f"두 번째 호출에서 count=240 기대, 실제: {calls[1]}"
    assert calls[1].kwargs["is_upper"] is False


@pytest.mark.asyncio
async def test_scan_universe_limit_in_log():
    """로그에 scan_universe_limit이 기록되는지 검증"""
    db = AsyncMock(spec=AsyncSession)
    redis_client = MagicMock()

    strategy_config = {
        "scan_universe_limit": 180,
        "min_rsi_momentum_score": 30,
        "rsi_momentum": {
            "rsi_threshold": 32.0,
            "min_3m_performance": -0.05,
        },
    }

    service = RsiMomentumScanService(db, redis_client, strategy_config)

    # KIS API 모킹
    mock_kis_stock = AsyncMock()
    mock_kis_stock.get_change_rank = AsyncMock(return_value=[])
    mock_kis_stock.get_volume_rank = AsyncMock(return_value=[])

    # 리포지토리 모킹
    with patch("app.domains.setting.repositories.SettingRepository") as mock_repo_cls:
        mock_repo = AsyncMock()
        mock_repo.find_config_id_by_strategy_type = AsyncMock(return_value=1)
        mock_repo_cls.return_value = mock_repo

        # get_trading_mode 모킹
        with patch(
            "app.worker.trading.strategy.swing.rsi_scan_service.get_trading_mode", new_callable=AsyncMock
        ) as mock_mode:
            mock_mode.return_value = "real"

            # logger 모킹
            with patch("app.worker.trading.strategy.swing.rsi_scan_service.logger") as mock_logger:
                with patch.object(service, "_get_kis_stock", return_value=mock_kis_stock):
                    await service.run()

        # 로그가 호출되었고, scan_universe_limit=180이 포함되었는지 검증
        mock_logger.info.assert_called()
        call_kwargs = mock_logger.info.call_args_list[0].kwargs
        assert "scan_universe_limit" in call_kwargs, "로그에 scan_universe_limit이 포함되어야 함"
        assert call_kwargs["scan_universe_limit"] == 180, (
            f"scan_universe_limit=180 기대, 실제: {call_kwargs['scan_universe_limit']}"
        )
