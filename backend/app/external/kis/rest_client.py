"""한국투자증권 REST API 클라이언트 (Rate Limiting, hashkey 자동 첨부)"""

import asyncio
import time
from typing import Any

import httpx
import structlog

from app.external.kis.auth import KisAuth
from app.external.kis.constants import API_PATHS, RATE_LIMIT_PER_SEC, get_domain, get_tr_id
from app.external.kis.exceptions import KisApiError, KisRateLimitedError

logger = structlog.get_logger()

# 주문성 API 경로 (hashkey 필요)
ORDER_API_PATHS = {API_PATHS["order_cash"], API_PATHS["order_cancel"]}

# 프로세스 전역 Rate Limiter — 모든 KisRestClient 인스턴스가 공유
_global_lock = asyncio.Lock()
_last_request_time: float = 0.0
_MIN_INTERVAL = 1.0 / RATE_LIMIT_PER_SEC  # 0.05초 (초당 20건)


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
        """공통 API 요청 (Rate Limiting + 자동 헤더 + hashkey)"""
        global _last_request_time
        async with _global_lock:
            now = time.monotonic()
            elapsed = now - _last_request_time
            if elapsed < _MIN_INTERVAL:
                await asyncio.sleep(_MIN_INTERVAL - elapsed)
            _last_request_time = time.monotonic()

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

        if response.status_code != 200:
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

            # Rate Limit 에러
            if msg_cd == "EGW00201":
                raise KisRateLimitedError()

            raise KisApiError(message=msg, details={"msg_cd": msg_cd, "rt_cd": rt_cd})

        return data

    async def close(self) -> None:
        """HTTP 클라이언트 종료"""
        await self._http.aclose()
