"""KisAuth.get_approval_key 의 발급 실패 backoff 검증.

WebSocket reconnect 가 5초 간격으로 일어나기 때문에 발급이 한 번 실패하면
한투 측 abuse 차단을 자극할 수 있다. _request_token 과 동일하게 Redis 잠금
키 (`kis:{mode}:approval_failure_lock`) 로 60초 동안 추가 시도를 차단한다.
"""

from __future__ import annotations

from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.external.kis.auth import (
    _TOKEN_FAILURE_BACKOFF_SEC,
    KisAuth,
    _redis_approval_failure_key,
    _redis_approval_key,
)
from app.external.kis.exceptions import KisAuthError


class _FakeRedis:
    """비동기 Redis 더미 — exists/setex/get 만 사용."""

    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    async def exists(self, key: str) -> int:
        return 1 if key in self.store else 0

    async def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value

    async def get(self, key: str) -> str | None:
        return self.store.get(key)


@pytest.fixture
def auth_with_fake_redis():
    """모의 모드 + FakeRedis 로 KisAuth 인스턴스 구성."""
    fake_redis = _FakeRedis()
    auth = KisAuth(
        redis_client=fake_redis,  # type: ignore[arg-type]
        mode="mock",
    )
    auth._app_key = "test-key"
    auth._app_secret = "test-secret"
    return auth, fake_redis


@pytest.mark.asyncio
async def test_get_approval_key_sets_backoff_on_network_error(auth_with_fake_redis, monkeypatch):
    """ConnectTimeout 시 backoff 키 저장 + KisAuthError."""
    auth, redis = auth_with_fake_redis

    monkeypatch.setattr(
        auth._http,
        "post",
        AsyncMock(side_effect=httpx.ConnectTimeout("")),
    )

    with pytest.raises(KisAuthError):
        await auth.get_approval_key()

    assert _redis_approval_failure_key("mock") in redis.store


@pytest.mark.asyncio
async def test_get_approval_key_sets_backoff_on_empty_response(auth_with_fake_redis, monkeypatch):
    """응답에 approval_key 가 비어있으면 backoff 키 저장."""
    auth, redis = auth_with_fake_redis

    response = MagicMock(spec=httpx.Response)
    response.json = MagicMock(return_value={"approval_key": ""})
    monkeypatch.setattr(auth._http, "post", AsyncMock(return_value=response))

    with pytest.raises(KisAuthError):
        await auth.get_approval_key()

    assert _redis_approval_failure_key("mock") in redis.store


@pytest.mark.asyncio
async def test_get_approval_key_short_circuits_during_backoff(auth_with_fake_redis, monkeypatch):
    """잠금 키가 살아있으면 httpx 호출 없이 즉시 KisAuthError."""
    auth, redis = auth_with_fake_redis

    # 잠금 키 미리 설정
    await redis.setex(
        _redis_approval_failure_key("mock"),
        _TOKEN_FAILURE_BACKOFF_SEC,
        "locked",
    )

    post_mock = AsyncMock()
    monkeypatch.setattr(auth._http, "post", post_mock)

    with pytest.raises(KisAuthError, match="backoff"):
        await auth.get_approval_key()

    post_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_approval_key_cache_hit_bypasses_backoff(auth_with_fake_redis, monkeypatch):
    """캐시된 approval_key 가 있으면 잠금과 무관하게 캐시 값 반환."""
    auth, redis = auth_with_fake_redis

    # 캐시와 잠금 둘 다 설정
    await redis.setex(_redis_approval_key("mock"), 100, "cached-approval")
    await redis.setex(
        _redis_approval_failure_key("mock"),
        _TOKEN_FAILURE_BACKOFF_SEC,
        "locked",
    )

    post_mock = AsyncMock()
    monkeypatch.setattr(auth._http, "post", post_mock)

    result = await auth.get_approval_key()
    assert result == "cached-approval"
    post_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_get_approval_key_succeeds_when_no_backoff(auth_with_fake_redis, monkeypatch):
    """잠금 없고 응답 정상이면 approval_key 반환 + 캐시 + backoff 키 미설정."""
    auth, redis = auth_with_fake_redis

    response = MagicMock(spec=httpx.Response)
    response.json = MagicMock(return_value={"approval_key": "appr-xyz"})
    monkeypatch.setattr(auth._http, "post", AsyncMock(return_value=response))

    result = await auth.get_approval_key()
    assert result == "appr-xyz"
    assert _redis_approval_failure_key("mock") not in redis.store
    assert redis.store.get(_redis_approval_key("mock")) == "appr-xyz"
