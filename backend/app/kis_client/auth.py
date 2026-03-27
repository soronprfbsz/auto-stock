"""한국투자증권 OAuth 토큰 관리 (Redis + 파일 이중 캐싱)"""

import json
import os
from datetime import datetime, timezone
from pathlib import Path

import httpx
import redis.asyncio as aioredis
import structlog

from app.config import settings
from app.kis_client.constants import API_PATHS, TOKEN_EXPIRE_SEC, get_domain
from app.kis_client.exceptions import KisAuthError

logger = structlog.get_logger()

# 토큰 파일 백업 경로
TOKEN_CACHE_FILE = Path("/tmp/kis_token_cache.json")
REDIS_TOKEN_KEY = "kis:access_token"
REDIS_APPROVAL_KEY = "kis:approval_key"


class KisAuth:
    """KIS API 인증 관리"""

    def __init__(
        self,
        app_key: str = "",
        app_secret: str = "",
        is_real: bool = False,
        redis_client: aioredis.Redis | None = None,
    ) -> None:
        self._app_key = app_key or settings.kis_app_key
        self._app_secret = app_secret or settings.kis_app_secret
        self._is_real = is_real if app_key else settings.kis_is_real
        self._redis = redis_client
        self._domain = get_domain(self._is_real)
        self._http = httpx.AsyncClient(timeout=10.0)

    async def get_access_token(self) -> str:
        """접근 토큰 획득 (Redis -> 파일 -> 신규 발급 순서)"""

        # 1. Redis 캐시 확인
        token = await self._get_token_from_redis()
        if token:
            return token

        # 2. 파일 백업 확인
        token = self._get_token_from_file()
        if token:
            await self._save_token_to_redis(token)
            return token

        # 3. 신규 발급
        token = await self._request_token()
        await self._save_token_cache(token)
        return token

    async def get_hashkey(self, body: dict) -> str:
        """주문성 API용 해시키 발급"""
        token = await self.get_access_token()
        url = f"{self._domain}{API_PATHS['hashkey']}"
        headers = {
            "Content-Type": "application/json",
            "appkey": self._app_key,
            "appsecret": self._app_secret,
        }
        response = await self._http.post(url, json=body, headers=headers)
        data = response.json()
        return data.get("HASH", "")

    async def get_approval_key(self) -> str:
        """WebSocket 접속키 발급"""

        # Redis 캐시 확인
        if self._redis:
            cached = await self._redis.get(REDIS_APPROVAL_KEY)
            if cached:
                return cached

        url = f"{self._domain}{API_PATHS['approval_key']}"
        body = {
            "grant_type": "client_credentials",
            "appkey": self._app_key,
            "secretkey": self._app_secret,
        }
        response = await self._http.post(url, json=body)
        data = response.json()
        approval_key = data.get("approval_key", "")

        if not approval_key:
            raise KisAuthError("WebSocket 접속키 발급 실패")

        # Redis에 캐싱 (24시간)
        if self._redis:
            await self._redis.setex(REDIS_APPROVAL_KEY, TOKEN_EXPIRE_SEC, approval_key)

        return approval_key

    @property
    def app_key(self) -> str:
        return self._app_key

    @property
    def app_secret(self) -> str:
        return self._app_secret

    @property
    def is_real(self) -> bool:
        return self._is_real

    # --- Private ---

    async def _request_token(self) -> str:
        """OAuth 토큰 신규 발급"""
        url = f"{self._domain}{API_PATHS['token']}"
        body = {
            "grant_type": "client_credentials",
            "appkey": self._app_key,
            "appsecret": self._app_secret,
        }
        logger.info("KIS 토큰 발급 요청", domain=self._domain)

        response = await self._http.post(url, json=body)
        if response.status_code != 200:
            raise KisAuthError(f"토큰 발급 실패: {response.status_code}")

        data = response.json()
        token = data.get("access_token", "")
        if not token:
            raise KisAuthError("토큰 발급 응답에 access_token이 없습니다.")

        logger.info("KIS 토큰 발급 성공")
        return token

    async def _get_token_from_redis(self) -> str | None:
        """Redis에서 토큰 조회"""
        if not self._redis:
            return None
        try:
            return await self._redis.get(REDIS_TOKEN_KEY)
        except Exception:
            logger.warning("Redis 토큰 조회 실패")
            return None

    def _get_token_from_file(self) -> str | None:
        """파일 백업에서 토큰 조회"""
        if not TOKEN_CACHE_FILE.exists():
            return None
        try:
            data = json.loads(TOKEN_CACHE_FILE.read_text())
            # 만료 시간 확인
            expires_at = datetime.fromisoformat(data["expires_at"])
            if datetime.now(timezone.utc) < expires_at:
                return data["access_token"]
            return None
        except Exception:
            return None

    async def _save_token_cache(self, token: str) -> None:
        """토큰을 Redis + 파일에 캐싱"""
        await self._save_token_to_redis(token)
        self._save_token_to_file(token)

    async def _save_token_to_redis(self, token: str) -> None:
        """Redis에 토큰 저장"""
        if not self._redis:
            return
        try:
            await self._redis.setex(REDIS_TOKEN_KEY, TOKEN_EXPIRE_SEC - 3600, token)
        except Exception:
            logger.warning("Redis 토큰 저장 실패")

    def _save_token_to_file(self, token: str) -> None:
        """파일에 토큰 백업 저장"""
        try:
            expires_at = datetime.now(timezone.utc).isoformat()
            data = {"access_token": token, "expires_at": expires_at}
            TOKEN_CACHE_FILE.write_text(json.dumps(data))
        except Exception:
            logger.warning("파일 토큰 저장 실패")

    async def close(self) -> None:
        """HTTP 클라이언트 종료"""
        await self._http.aclose()
