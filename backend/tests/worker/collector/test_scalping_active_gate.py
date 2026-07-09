"""DataCollector._is_scalping_active — 스캘핑 비활성 시 스크리닝 게이트.

collector 스크리닝은 scalping_vwap 전용 후보 생성 경로(SCALPING_SCAN_STRATEGY_TYPE)다.
그 후보를 소비하는 엔진은 strategy_config.is_active 로만 기동되므로, 스캘핑이 비활성이면
스크리닝은 아무도 소비하지 않는 후보를 만들며 KIS rate limit·DB·구독만 소모한다.
전략 비활성 = 관련 활동 완전 정지가 되도록 스크리닝을 건너뛴다.
"""

from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.collector.collector import SCALPING_SCAN_STRATEGY_TYPE, DataCollector


def _make_collector() -> DataCollector:
    return DataCollector(db=MagicMock(), redis_client=MagicMock())


def _patch_active_configs(monkeypatch: pytest.MonkeyPatch, strategy_types: list[str]) -> None:
    # _is_scalping_active 는 함수-로컬 import 하므로 원본 모듈 경로를 패치한다.
    configs = [SimpleNamespace(config={"strategy_type": st}) for st in strategy_types]
    fake_repo = MagicMock()
    fake_repo.find_active_strategy_configs = AsyncMock(return_value=configs)
    monkeypatch.setattr("app.domains.setting.repositories.SettingRepository", lambda _db: fake_repo)


@pytest.mark.asyncio
async def test_scalping_active_when_present(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_active_configs(monkeypatch, ["daytrading", SCALPING_SCAN_STRATEGY_TYPE, "pullback"])
    assert await _make_collector()._is_scalping_active() is True


@pytest.mark.asyncio
async def test_scalping_inactive_when_absent(monkeypatch: pytest.MonkeyPatch) -> None:
    # scalping_vwap 이 활성 목록에 없음 — 은퇴(비활성) 상태
    _patch_active_configs(monkeypatch, ["daytrading", "pullback", "breakout"])
    assert await _make_collector()._is_scalping_active() is False


@pytest.mark.asyncio
async def test_scalping_inactive_when_no_active_configs(monkeypatch: pytest.MonkeyPatch) -> None:
    _patch_active_configs(monkeypatch, [])
    assert await _make_collector()._is_scalping_active() is False
