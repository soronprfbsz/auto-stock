"""KIS↔DB 체결 정합성 검증 — 교차-사이클 dedup.

회귀 방지: 같은 불일치(같은 KIS-only / DB-only 주문번호 집합)에 대해서는
사이클이 반복돼도 텔레그램 알림이 한 번만 발사돼야 한다. 로그(warning)는
디버깅용으로 매번 남긴다. Redis 장애 시엔 안전상 알림을 막지 않는다.
"""

from dataclasses import dataclass
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.worker.trading.executor import trade_verifier
from app.worker.trading.executor.trade_verifier import verify_today_trades


@dataclass
class _FakeExec:
    order_no: str
    stock_name: str = "테스트"
    stock_code: str = "000000"
    side: str = "buy"
    quantity: int = 1
    price: int = 1000


@dataclass
class _FakeTrade:
    kis_order_no: str | None
    stock_name: str = "테스트"
    stock_code: str = "000000"
    strategy_type: str | None = "swing"
    side: str = "buy"
    quantity: int = 1
    price: int = 1000
    status: str = "filled"


def _make_db(trades):
    scalars = MagicMock()
    scalars.all.return_value = trades
    result = MagicMock()
    result.scalars.return_value = scalars
    db = MagicMock()
    db.execute = AsyncMock(return_value=result)
    return db


def _make_kis(execs):
    kis = MagicMock()
    kis.get_executions = AsyncMock(return_value=execs)
    return kis


class _FakeRedis:
    def __init__(self, initial: str | None = None, fail_get: bool = False) -> None:
        self._value = initial
        self._fail_get = fail_get
        self.set_calls: list[tuple[str, str, int | None]] = []
        self.delete_calls: list[str] = []

    async def get(self, key: str):
        if self._fail_get:
            raise RuntimeError("redis down")
        return self._value

    async def set(self, key: str, value: str, ex: int | None = None) -> None:
        self._value = value
        self.set_calls.append((key, value, ex))

    async def delete(self, key: str) -> None:
        self.delete_calls.append(key)
        self._value = None


@pytest.fixture
def captured_telegram(monkeypatch):
    sent: list[str] = []
    monkeypatch.setattr(
        trade_verifier,
        "send_telegram",
        AsyncMock(side_effect=lambda msg: sent.append(msg)),
    )
    return sent


@pytest.mark.asyncio
async def test_no_discrepancy_does_not_alert(captured_telegram):
    """일치 → Telegram 호출 없음, Redis set 호출 없음, dedup key 삭제."""
    redis = _FakeRedis(initial="stale_hash")
    await verify_today_trades(
        _make_db([_FakeTrade("100")]),
        _make_kis([_FakeExec("100")]),
        trading_mode="real",
        redis_client=redis,
    )
    assert captured_telegram == []
    assert redis.set_calls == []
    assert redis.delete_calls == ["verify:last_alert_hash"]  # stale hash 정리


@pytest.mark.asyncio
async def test_new_discrepancy_alerts_and_stores_hash(captured_telegram):
    """불일치 첫 발생 → Telegram + Redis SET with TTL."""
    redis = _FakeRedis(initial=None)
    await verify_today_trades(
        _make_db([]),
        _make_kis([_FakeExec("100")]),
        trading_mode="real",
        redis_client=redis,
    )
    assert len(captured_telegram) == 1
    assert len(redis.set_calls) == 1
    key, _, ttl = redis.set_calls[0]
    assert key == "verify:last_alert_hash"
    assert ttl is not None and ttl > 0


@pytest.mark.asyncio
async def test_same_discrepancy_suppressed(captured_telegram):
    """동일 불일치 재발생 → 두 번째 호출은 Telegram 미발사."""
    redis = _FakeRedis()
    await verify_today_trades(_make_db([]), _make_kis([_FakeExec("100")]), "real", redis_client=redis)
    assert len(captured_telegram) == 1

    captured_telegram.clear()
    await verify_today_trades(_make_db([]), _make_kis([_FakeExec("100")]), "real", redis_client=redis)
    assert captured_telegram == []


@pytest.mark.asyncio
async def test_different_discrepancy_alerts_again(captured_telegram):
    """불일치 주문번호 집합이 달라지면 새 Telegram 발사."""
    redis = _FakeRedis()
    await verify_today_trades(_make_db([]), _make_kis([_FakeExec("100")]), "real", redis_client=redis)
    assert len(captured_telegram) == 1

    captured_telegram.clear()
    await verify_today_trades(_make_db([]), _make_kis([_FakeExec("200")]), "real", redis_client=redis)
    assert len(captured_telegram) == 1


@pytest.mark.asyncio
async def test_redis_failure_does_not_suppress(captured_telegram):
    """Redis 장애 시 알림을 막지 않는다 (safety)."""
    redis = _FakeRedis(fail_get=True)
    await verify_today_trades(_make_db([]), _make_kis([_FakeExec("100")]), "real", redis_client=redis)
    assert len(captured_telegram) == 1


@pytest.mark.asyncio
async def test_no_redis_client_works_legacy(captured_telegram):
    """redis_client=None(미주입) 환경에서도 종전처럼 알림."""
    await verify_today_trades(_make_db([]), _make_kis([_FakeExec("100")]), "real", redis_client=None)
    assert len(captured_telegram) == 1


@pytest.mark.asyncio
async def test_unconfirmed_db_only_not_flagged(captured_telegram):
    """unconfirmed 매수(동시호가 미체결 등)는 KIS 체결내역에 없어도 db_only 오탐 금지.

    회귀: 2026-06-12 동시호가 주문 3건이 15:30 체결 전 verifier(15:24 재시작 트리거)에
    'DB에만 3건'으로 오탐. unconfirmed 는 reconciler가 처리하므로 경고 대상 아님.
    """
    redis = _FakeRedis()
    # KIS 체결내역엔 다른 주문(200)만 있고, DB엔 unconfirmed 주문(999)만 있음
    await verify_today_trades(
        _make_db([_FakeTrade("999", status="unconfirmed")]),
        _make_kis([_FakeExec("200")]),
        "real",
        redis_client=redis,
    )
    # 999는 unconfirmed라 db_only 제외. 200은 kis_only → kis_only 경고는 발생(정상).
    # (헤더 "KIS에만 N건 / DB에만 0건"엔 'DB에만'이 항상 있으므로 상세 라인으로 검사)
    assert len(captured_telegram) == 1
    assert "DB에만 존재" not in captured_telegram[0]
    assert "KIS에만 존재" in captured_telegram[0]


@pytest.mark.asyncio
async def test_confirmed_db_only_still_flagged(captured_telegram):
    """확정(filled) 거래가 KIS 체결내역에 없으면 여전히 db_only 경고(진짜 유령)."""
    redis = _FakeRedis()
    await verify_today_trades(
        _make_db([_FakeTrade("999", status="filled")]),
        _make_kis([_FakeExec("200")]),
        "real",
        redis_client=redis,
    )
    assert len(captured_telegram) == 1
    assert "DB에만" in captured_telegram[0]
