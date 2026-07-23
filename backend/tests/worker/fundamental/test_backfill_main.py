"""backfill.py::main 오케스트레이션 분기 테스트.

FIX A: backfill_universe 가 DART 한도 초과로 조기 중단(False)하면
main 은 ③ 가격 백필을 건너뛰고 "백필 완료"를 로그하지 않아야 한다.
그렇지 않으면 잘린 백필이 성공처럼 보인다(quota abort 가 오케스트레이터까지 전파되지 않음).
"""

import contextlib

import pytest

import app.worker.fundamental.backfill as backfill_module
from tests.worker.fundamental.conftest import LogRecorder


class _FakeRedis:
    async def aclose(self) -> None:
        pass


class _FakeEngine:
    async def dispose(self) -> None:
        pass


async def _fake_create_kis_stock(redis_client):
    return object()


async def _fake_build_universe(dart, kis, session, top_n):
    return None


def _patch_common(monkeypatch, db_session):
    @contextlib.asynccontextmanager
    async def _fake_session_factory():
        yield db_session

    monkeypatch.setattr(backfill_module, "async_session_factory", _fake_session_factory)
    monkeypatch.setattr(backfill_module, "engine", _FakeEngine())
    monkeypatch.setattr(backfill_module.aioredis, "from_url", lambda url: _FakeRedis())
    monkeypatch.setattr(backfill_module, "DartFundamentalsClient", lambda: object())
    monkeypatch.setattr(backfill_module, "create_kis_stock", _fake_create_kis_stock)
    monkeypatch.setattr(backfill_module, "build_universe", _fake_build_universe)


@pytest.mark.asyncio
async def test_main_skips_price_backfill_and_omits_completion_log_when_quota_aborted(db_session, monkeypatch):
    _patch_common(monkeypatch, db_session)
    recorder = LogRecorder()
    monkeypatch.setattr(backfill_module, "logger", recorder)

    price_calls = []

    async def _fake_backfill_universe(dart, session, universe, years):
        return False

    async def _fake_backfill_prices(*args, **kwargs):
        price_calls.append(1)
        return 0

    monkeypatch.setattr(backfill_module, "backfill_universe", _fake_backfill_universe)
    monkeypatch.setattr(backfill_module, "backfill_prices", _fake_backfill_prices)

    await backfill_module.main(top_n=1, start_year=2023)

    assert price_calls == []  # ③ 가격 백필은 실행되면 안 된다
    events = [event for _, event, _ in recorder.events]
    assert "백필 완료" not in events  # 중단된 백필을 완료로 오보고하면 안 된다
    assert "백필 중단 — DART 한도 초과" in events


@pytest.mark.asyncio
async def test_main_runs_price_backfill_and_logs_completion_when_backfill_universe_finishes(db_session, monkeypatch):
    _patch_common(monkeypatch, db_session)
    recorder = LogRecorder()
    monkeypatch.setattr(backfill_module, "logger", recorder)

    price_calls = []

    async def _fake_backfill_universe(dart, session, universe, years):
        return True

    async def _fake_backfill_prices(*args, **kwargs):
        price_calls.append(1)
        return 0

    monkeypatch.setattr(backfill_module, "backfill_universe", _fake_backfill_universe)
    monkeypatch.setattr(backfill_module, "backfill_prices", _fake_backfill_prices)

    await backfill_module.main(top_n=1, start_year=2023)

    assert price_calls == [1]  # 정상 완료 시 ③ 가격 백필은 그대로 실행돼야 한다
    events = [event for _, event, _ in recorder.events]
    assert "백필 완료" in events
    assert "백필 중단 — DART 한도 초과" not in events
