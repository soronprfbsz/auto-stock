"""한국투자증권 REST API 클라이언트 (Rate Limiting, hashkey 자동 첨부)"""

import asyncio
import time
from typing import Any

import httpx
import structlog

from app.external.kis.auth import KisAuth
from app.external.kis.constants import API_PATHS, get_domain, get_rate_limit_per_sec, get_tr_id
from app.external.kis.exceptions import KisApiError, KisRateLimitedError

logger = structlog.get_logger()

# 주문성 API 경로 (hashkey 필요)
ORDER_API_PATHS = {API_PATHS["order_cash"], API_PATHS["order_cancel"]}

# 프로세스 전역 Rate Limiter — 실전/모의 모드별로 분리
_rate_limit_locks = {
    "real": asyncio.Lock(),
    "mock": asyncio.Lock(),
}
_last_request_time_by_mode: dict[str, float] = {
    "real": 0.0,
    "mock": 0.0,
}

# Rate Limit 재시도 설정
_MAX_RATE_LIMIT_RETRIES = 3
_RATE_LIMIT_BACKOFF_BASE = 0.3  # 초 (0.3, 0.6, 1.2)


class KisRestClient:
    """KIS REST API 클라이언트"""

    def __init__(self, auth: KisAuth) -> None:
        self._auth = auth
        self._domain = get_domain(auth.is_real)
        self._http = httpx.AsyncClient(timeout=10.0)

    @property
    def auth(self) -> KisAuth:
        return self._auth

    async def get(self, path: str, tr_id_name: str, params: dict[str, Any] | None = None) -> dict:
        """GET 요청"""
        return await self._request("GET", path, tr_id_name, params=params)

    async def post(self, path: str, tr_id_name: str, body: dict[str, Any] | None = None) -> dict:
        """POST 요청"""
        return await self._request("POST", path, tr_id_name, body=body)

    async def _request(
        self,
        method: str,
        path: str,
        tr_id_name: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict:
        """공통 API 요청 (Rate Limiting + 자동 헤더 + hashkey + Rate Limit 재시도)"""
        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            try:
                return await self._request_once(method, path, tr_id_name, params, body)
            except KisRateLimitedError:
                if attempt >= _MAX_RATE_LIMIT_RETRIES:
                    raise
                backoff = _RATE_LIMIT_BACKOFF_BASE * (2 ** attempt)
                logger.warning(
                    "KIS Rate Limit 초과, 재시도 대기",
                    path=path, attempt=attempt + 1, backoff_sec=backoff,
                )
                await asyncio.sleep(backoff)
        raise KisRateLimitedError()  # unreachable, for type checker

    async def _request_once(
        self,
        method: str,
        path: str,
        tr_id_name: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict:
        """단일 API 요청 (Rate Limiting + 자동 헤더 + hashkey)"""
        mode_key = "real" if self._auth.is_real else "mock"
        min_interval = 1.0 / get_rate_limit_per_sec(self._auth.is_real)
        async with _rate_limit_locks[mode_key]:
            now = time.monotonic()
            elapsed = now - _last_request_time_by_mode[mode_key]
            if elapsed < min_interval:
                await asyncio.sleep(min_interval - elapsed)
            _last_request_time_by_mode[mode_key] = time.monotonic()

        token = await self._auth.get_access_token()
        tr_id = get_tr_id(tr_id_name, self._auth.is_real)
        url = f"{self._domain}{path}"

        headers = {
            "Content-Type": "application/json; charset=utf-8",
            "authorization": f"Bearer {token}",
            "appkey": self._auth.app_key,
            "appsecret": self._auth.app_secret,
            "tr_id": tr_id,
            "custtype": "P",
        }

        # 주문성 API: hashkey 자동 첨부
        if path in ORDER_API_PATHS and body:
            hashkey = await self._auth.get_hashkey(body)
            headers["hashkey"] = hashkey

        logger.debug("KIS API 요청", method=method, path=path, tr_id=tr_id)

        if method == "GET":
            response = await self._http.get(url, headers=headers, params=params)
        else:
            response = await self._http.post(url, headers=headers, json=body)

        # HTTP 비정상 응답: 본문에서 Rate Limit 에러(EGW00201)를 먼저 확인
        if response.status_code != 200:
            if self._is_rate_limited_response(response):
                raise KisRateLimitedError()
            logger.error(
                "KIS API HTTP 오류",
                path=path, status=response.status_code,
                body=response.text[:200] if response.text else "(empty)",
            )
            raise KisApiError(
                message=f"KIS API HTTP {response.status_code}",
                details={"path": path, "status": response.status_code},
            )

        try:
            data = response.json()
        except Exception:
            logger.error("KIS API 응답 JSON 파싱 실패", path=path, body=response.text[:200])
            raise KisApiError(
                message="KIS API 응답이 올바른 JSON이 아닙니다",
                details={"path": path, "raw": response.text[:200]},
            )

        # 에러 처리
        rt_cd = data.get("rt_cd", "")
        if rt_cd != "0" and rt_cd != "":
            msg_cd = data.get("msg_cd", "")
            msg = data.get("msg1", "알 수 없는 오류")

            if msg_cd == "EGW00201":
                raise KisRateLimitedError()

            raise KisApiError(message=msg, details={"msg_cd": msg_cd, "rt_cd": rt_cd})

        return data

    @staticmethod
    def _is_rate_limited_response(response: httpx.Response) -> bool:
        """HTTP 비정상 응답 본문에서 Rate Limit 에러 코드를 탐지한다."""
        try:
            body = response.json()
            return body.get("message") == "EGW00201" or body.get("msg_cd") == "EGW00201"
        except Exception:
            return False

    async def close(self) -> None:
        """HTTP 클라이언트 종료"""
        await self._http.aclose()
