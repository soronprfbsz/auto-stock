"""MultiStrategyEngine 의 체결 정합성 검증 한 번만 호출 보장.

회귀 방지: 과거엔 verify_today_trades 가 swing/tick 엔진 startup 마다 호출돼
한 사이클당 5~6번 텔레그램 알림이 폭주했다. 오케스트레이터에서 사이클당 1회만
호출하도록 _verify_trades_once 헬퍼로 이관했고, 엔진 startup 에선 호출하지 않는다.
"""

import ast
from pathlib import Path
from unittest.mock import AsyncMock

import pytest

from app.worker.trading.core.multi_engine import MultiStrategyEngine


@pytest.fixture
def engine():
    return MultiStrategyEngine(AsyncMock(), AsyncMock())


@pytest.mark.asyncio
async def test_verify_trades_once_invokes_verifier(monkeypatch, engine):
    """헬퍼는 verify_today_trades 를 정확히 1회 호출한다."""
    called = []

    async def _fake_verify(db, kis_stock, trading_mode, redis_client=None):
        called.append((db, kis_stock, trading_mode, redis_client))

    monkeypatch.setattr("app.worker.trading.core.multi_engine.verify_today_trades", _fake_verify)

    fake_kis = object()
    await engine._verify_trades_once(fake_kis, "real")

    assert len(called) == 1
    assert called[0][1] is fake_kis
    assert called[0][2] == "real"
    assert called[0][3] is engine._redis  # dedup용 redis 주입 확인


@pytest.mark.asyncio
async def test_verify_trades_once_swallows_exception(monkeypatch, engine):
    """KIS 조회 실패 등 예외는 삼키고 cycle 진행을 막지 않는다."""

    async def _raising_verify(db, kis_stock, trading_mode, redis_client=None):
        raise RuntimeError("KIS unavailable")

    monkeypatch.setattr("app.worker.trading.core.multi_engine.verify_today_trades", _raising_verify)

    # 예외가 전파되면 안 됨
    await engine._verify_trades_once(object(), "mock")


def _module_imports(path: Path) -> set[str]:
    """해당 모듈이 import 하는 심볼 집합 (from x import y 형식 기준)."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    symbols: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.ImportFrom):
            for alias in node.names:
                symbols.add(alias.name)
    return symbols


# 프로젝트 루트(=backend/) 기준 경로
_BACKEND_ROOT = Path(__file__).resolve().parents[3]
_SWING_ENGINE = _BACKEND_ROOT / "app/worker/trading/strategy/swing/engine.py"
_TICK_ENGINE = _BACKEND_ROOT / "app/worker/trading/strategy/_shared/tick/engine.py"
_MULTI_ENGINE = _BACKEND_ROOT / "app/worker/trading/core/multi_engine.py"


def test_swing_engine_does_not_import_verify_today_trades():
    """회귀 방지: SwingEngine 모듈은 verify_today_trades 를 직접 호출하지 않는다."""
    assert "verify_today_trades" not in _module_imports(_SWING_ENGINE)


def test_tick_engine_does_not_import_verify_today_trades():
    """회귀 방지: TickEngine 모듈은 verify_today_trades 를 직접 호출하지 않는다."""
    assert "verify_today_trades" not in _module_imports(_TICK_ENGINE)


def test_multi_engine_imports_verify_today_trades():
    """오케스트레이터에 단일 호출이 위치한다."""
    assert "verify_today_trades" in _module_imports(_MULTI_ENGINE)
