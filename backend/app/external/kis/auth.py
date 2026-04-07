"""한국투자증권 OAuth 토큰 관리 (Redis + 파일 이중 캐싱)"""

import json
from datetime import datetime, timezone
from pathlib import Path

import httpx
import redis.asyncio as aioredis
import structlog

from app.config import settings
from app.external.kis.constants import API_PATHS, TOKEN_EXPIRE_SEC, get_domain
from app.external.kis.exceptions import KisAuthError

logger = structlog.get_logger()


def _redis_token_key(mode: str) -> str:
    """모드별 Redis 토큰 캐시 키"""
    return f"kis:{mode}:access_token"


def _redis_approval_key(mode: str) -> str:
    """모드별 Redis 접속키 캐시 키"""
    return f"kis:{mode}:approval_key"


def _token_cache_file(mode: str) -> Path:
    """모드별 파일 토큰 캐시 경로"""
    cache_dir = Path("/data/auto-stock/cache")
    cache_dir.mkdir(parents=True, exist_ok=True)
    return cache_dir / f"kis_token_cache_{mode}.json"


async def get_trading_mode(redis_client: aioredis.Redis) -> str:
    """Redis에서 현재 거래 모드 조회. 없으면 settings.kis_default_mode 반환"""
    try:
        mode = await redis_client.get("system:trading_mode")
        if mode:
            return mode if isinstance(mode, str) else mode.decode()
    except Exception:
        logger.warning("Redis 거래 모드 조회 실패")
    return settings.kis_default_mode


class KisAuth:
    """KIS API 인증 관리"""

    def __init__(
        self,
        app_key: str = "",
        app_secret: str = "",
        is_real: bool = False,
        redis_client: aioredis.Redis | None = None,
        mode: str | None = None,
    ) -> None:
        self._redis = redis_client
        self._mode = mode  # None이면 나중에 Redis에서 조회
        self._mode_resolved = False

        if app_key:
            # 명시적 키 지정 (하위 호환)
            self._app_key = app_key
            self._app_secret = app_secret
            self._is_real = is_real
            self._account_no = settings.kis_account_no
            self._mode = "real" if is_real else "mock"
            self._mode_resolved = True
        elif mode is not None:
            # 모드 명시적 지정
            self._apply_mode(mode)
            self._mode_resolved = True
        else:
            # 지연 해석: 첫 사용 시 Redis에서 모드 읽기
            self._app_key = ""
            self._app_secret = ""
            self._is_real = False
            self._account_no = ""

        self._http = httpx.AsyncClient(timeout=10.0)

    def _apply_mode(self, mode: str) -> None:
        """모드에 따라 인증 정보 설정"""
        self._mode = mode
        if mode == "real":
            self._app_key = settings.kis_app_key
            self._app_secret = settings.kis_app_secret
            self._account_no = settings.kis_account_no
            self._is_real = True
        else:
            self._app_key = settings.kis_mock_app_key or settings.kis_app_key
            self._app_secret = settings.kis_mock_app_secret or settings.kis_app_secret
            self._account_no = settings.kis_mock_account_no or settings.kis_account_no
            self._is_real = False
        self._domain = get_domain(self._is_real)

    async def _ensure_mode_resolved(self) -> None:
        """모드가 아직 결정되지 않았으면 Redis에서 조회"""
        if self._mode_resolved:
            return
        if self._redis:
            mode = await get_trading_mode(self._redis)
        else:
            mode = settings.kis_default_mode
        self._apply_mode(mode)
        self._mode_resolved = True

    async def get_access_token(self) -> str:
        """접근 토큰 획득 (Redis -> 파일 -> 신규 발급 순서)"""
        await self._ensure_mode_resolved()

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
        await self._ensure_mode_resolved()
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
        await self._ensure_mode_resolved()
        approval_redis_key = _redis_approval_key(self._mode)

        # Redis 캐시 확인
        if self._redis:
            cached = await self._redis.get(approval_redis_key)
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
            await self._redis.setex(approval_redis_key, TOKEN_EXPIRE_SEC, approval_key)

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

    @property
    def account_no(self) -> str:
        return self._account_no

    @property
    def mode(self) -> str:
        return self._mode or settings.kis_default_mode

    # --- Private ---

    async def _request_token(self) -> str:
        """OAuth 토큰 신규 발급"""
        url = f"{self._domain}{API_PATHS['token']}"
        body = {
            "grant_type": "client_credentials",
            "appkey": self._app_key,
            "appsecret": self._app_secret,
        }
        logger.info("KIS 토큰 발급 요청", domain=self._domain, mode=self._mode)

        response = await self._http.post(url, json=body)
        if response.status_code != 200:
            body_text = response.text[:500] if response.text else "(empty)"
            logger.error("KIS 토큰 발급 실패", status=response.status_code, body=body_text, domain=self._domain)
            raise KisAuthError(f"토큰 발급 실패: {response.status_code} - {body_text[:200]}")

        data = response.json()
        token = data.get("access_token", "")
        if not token:
            raise KisAuthError("토큰 발급 응답에 access_token이 없습니다.")

        logger.info("KIS 토큰 발급 성공", mode=self._mode)
        return token

    async def _get_token_from_redis(self) -> str | None:
        """Redis에서 토큰 조회"""
        if not self._redis:
            return None
        try:
            return await self._redis.get(_redis_token_key(self._mode))
        except Exception:
            logger.warning("Redis 토큰 조회 실패")
            return None

    def _get_token_from_file(self) -> str | None:
        """파일 백업에서 토큰 조회"""
        cache_file = _token_cache_file(self._mode)
        if not cache_file.exists():
            return None
        try:
            data = json.loads(cache_file.read_text())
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
            await self._redis.setex(
                _redis_token_key(self._mode), TOKEN_EXPIRE_SEC - 3600, token
            )
        except Exception:
            logger.warning("Redis 토큰 저장 실패")

    def _save_token_to_file(self, token: str) -> None:
        """파일에 토큰 백업 저장"""
        try:
            expires_at = datetime.now(timezone.utc).isoformat()
            data = {"access_token": token, "expires_at": expires_at}
            _token_cache_file(self._mode).write_text(json.dumps(data))
        except Exception:
            logger.warning("파일 토큰 저장 실패")

    async def close(self) -> None:
        """HTTP 클라이언트 종료"""
        await self._http.aclose()
