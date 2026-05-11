"""KisAuth 의 토큰 발급 실패 backoff 동작 검증.

직전 발급이 실패하면 _TOKEN_FAILURE_BACKOFF_SEC 동안은 KIS 를 다시 두드리지
않아야 한다 (한투의 IP-단위 abuse 차단을 자극하지 않기 위함). Redis 잠금 키로
모든 워커 프로세스가 공유한다.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from app.external.kis.auth import (
    _TOKEN_FAILURE_BACKOFF_SEC,
    KisAuth,
    _redis_token_failure_key,
)
from app.external.kis.constants import TOKEN_EXPIRE_SEC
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
def auth_with_fake_redis(monkeypatch):
    """모의 모드 + FakeRedis 로 KisAuth 인스턴스 구성. httpx 호출 없음."""
    fake_redis = _FakeRedis()
    auth = KisAuth(
        redis_client=fake_redis,  # type: ignore[arg-type]
        mode="mock",
    )
    # app_key 가 settings 에서 비어있을 수 있으므로 테스트용 더미 주입
    auth._app_key = "test-key"
    auth._app_secret = "test-secret"
    return auth, fake_redis


@pytest.mark.asyncio
async def test_request_token_sets_backoff_on_http_error(auth_with_fake_redis, monkeypatch):
    """HTTP 비-200 응답 시 backoff 잠금 키가 Redis 에 저장된다."""
    auth, redis = auth_with_fake_redis

    response = MagicMock(spec=httpx.Response)
    response.status_code = 500
    response.text = "internal"
    monkeypatch.setattr(auth._http, "post", AsyncMock(return_value=response))

    with pytest.raises(KisAuthError):
        await auth._request_token()

    assert _redis_token_failure_key("mock") in redis.store


@pytest.mark.asyncio
async def test_request_token_sets_backoff_on_network_error(auth_with_fake_redis, monkeypatch):
    """ConnectTimeout 등 네트워크 예외도 동일하게 backoff 키를 남긴다."""
    auth, redis = auth_with_fake_redis

    monkeypatch.setattr(
        auth._http,
        "post",
        AsyncMock(side_effect=httpx.ConnectTimeout("")),
    )

    with pytest.raises(KisAuthError):
        await auth._request_token()

    assert _redis_token_failure_key("mock") in redis.store


@pytest.mark.asyncio
async def test_request_token_short_circuits_during_backoff(auth_with_fake_redis, monkeypatch):
    """잠금 키가 살아있으면 httpx 를 호출하지 않고 즉시 KisAuthError."""
    auth, redis = auth_with_fake_redis

    # 잠금 키 미리 설정
    await redis.setex(
        _redis_token_failure_key("mock"),
        _TOKEN_FAILURE_BACKOFF_SEC,
        "locked",
    )

    post_mock = AsyncMock()
    monkeypatch.setattr(auth._http, "post", post_mock)

    with pytest.raises(KisAuthError, match="backoff"):
        await auth._request_token()

    post_mock.assert_not_awaited()


@pytest.mark.asyncio
async def test_request_token_succeeds_when_no_backoff(auth_with_fake_redis, monkeypatch):
    """잠금 키 없고 응답 정상이면 토큰 반환 + backoff 키 미설정."""
    auth, redis = auth_with_fake_redis

    response = MagicMock(spec=httpx.Response)
    response.status_code = 200
    response.json = MagicMock(return_value={"access_token": "tok-123"})
    monkeypatch.setattr(auth._http, "post", AsyncMock(return_value=response))

    token = await auth._request_token()
    assert token == "tok-123"
    assert _redis_token_failure_key("mock") not in redis.store


def test_save_token_to_file_uses_future_expiry(auth_with_fake_redis, tmp_path, monkeypatch):
    """파일 캐시의 expires_at 이 발급 시점이 아니라 미래로 설정된다."""
    auth, _ = auth_with_fake_redis

    # 캐시 파일 경로를 tmp 로 우회
    monkeypatch.setattr(
        "app.external.kis.auth._token_cache_file",
        lambda mode: tmp_path / f"kis_token_cache_{mode}.json",
    )

    before = datetime.now(timezone.utc)
    auth._save_token_to_file("tok-xyz")
    after = datetime.now(timezone.utc)

    cache_file: Path = tmp_path / "kis_token_cache_mock.json"
    assert cache_file.exists()
    data = json.loads(cache_file.read_text())
    assert data["access_token"] == "tok-xyz"

    expires_at = datetime.fromisoformat(data["expires_at"])
    expected_min = before + timedelta(seconds=TOKEN_EXPIRE_SEC - 3600)
    expected_max = after + timedelta(seconds=TOKEN_EXPIRE_SEC - 3600)
    # 발급 시점이 아닌 미래 만료 시각이어야 함
    assert expires_at > before + timedelta(hours=1)
    assert expected_min <= expires_at <= expected_max
