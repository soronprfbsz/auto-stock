"""한국투자증권 REST API 클라이언트 (PriorityQueue Dispatcher + Redis Sliding Window)"""

import asyncio
import time
from enum import IntEnum
from typing import Any, Awaitable, Callable

import httpx
import redis.asyncio as aioredis
import structlog

from app.external.kis.auth import KisAuth
from app.external.kis.constants import API_PATHS, get_domain, get_rate_limit_per_sec, get_tr_id
from app.external.kis.exceptions import KisApiError, KisRateLimitedError

logger = structlog.get_logger()

# 주문성 API 경로 (hashkey 필요)
ORDER_API_PATHS = {API_PATHS["order_cash"], API_PATHS["order_cancel"]}

# Rate Limit 재시도 설정 — 매수/매도 주문 포함 모든 KIS REST 호출에 적용
# 주문 배치 시점(예약형 전략이 수 초 내 다수 종목 발주)에 분당 한도에 걸리면
# 일부 종목이 누락될 수 있어 재시도 횟수를 여유 있게 설정한다.
_RATE_LIMIT_BACKOFFS = [0.3, 0.6, 1.0, 2.0]  # 초 — 재시도 사이 점진적 딜레이
_MAX_RATE_LIMIT_RETRIES = len(_RATE_LIMIT_BACKOFFS)


class RequestPriority(IntEnum):
    """KIS API 요청 우선순위 (낮을수록 우선)"""

    ORDER = 0  # 매수/매도/취소
    EXIT_CHECK = 1  # 보유종목 현재가
    BALANCE = 2  # 잔고/예수금
    REALTIME_SCAN = 3  # 실시간 스캔
    BATCH_SCAN = 4  # 배치/수동 스캔


# tr_id_name → priority 매핑
_TR_ID_PRIORITY_MAP: dict[str, RequestPriority] = {
    # ORDER
    "buy": RequestPriority.ORDER,
    "sell": RequestPriority.ORDER,
    "cancel": RequestPriority.ORDER,
    "modify": RequestPriority.ORDER,
    # EXIT_CHECK
    "price": RequestPriority.EXIT_CHECK,
    "asking_price": RequestPriority.EXIT_CHECK,
    # BALANCE
    "balance": RequestPriority.BALANCE,
    "buyable": RequestPriority.BALANCE,
    "executions": RequestPriority.BALANCE,
    "account_balance": RequestPriority.BALANCE,
    # BATCH_SCAN
    "volume_rank": RequestPriority.BATCH_SCAN,
    "change_rank": RequestPriority.BATCH_SCAN,
    "daily_price": RequestPriority.BATCH_SCAN,
    "minute_chart": RequestPriority.BATCH_SCAN,
    # 과거일 분봉 — 장마감 후 유니버스 라벨링이 종목당 ~13회 호출하므로, 미매핑 시
    # 기본값(REALTIME_SCAN)으로 떨어져 실시간 스캔보다 앞서게 된다.
    "minute_by_date": RequestPriority.BATCH_SCAN,
    "index_price": RequestPriority.BATCH_SCAN,
}


def _infer_priority(tr_id_name: str) -> RequestPriority:
    """tr_id_name으로 요청 우선순위 자동 추론"""
    return _TR_ID_PRIORITY_MAP.get(tr_id_name, RequestPriority.REALTIME_SCAN)


# 종목코드를 담는 KIS 파라미터 키 — 시세조회(GET params)는 소문자 fid_input_iscd,
# 주문성(POST body)은 대문자 PDNO. 둘 중 먼저 발견되는 값을 로깅에 사용.
_STOCK_CODE_KEYS = ("fid_input_iscd", "FID_INPUT_ISCD", "PDNO", "pdno")


def _extract_stock_code(params: dict | None, body: dict | None) -> str | None:
    """요청 params/body 에서 종목코드를 추출한다 (로깅용). 없으면 None."""
    for src in (params, body):
        if not src:
            continue
        for key in _STOCK_CODE_KEYS:
            val = src.get(key)
            if val:
                return str(val)
    return None


class _RequestDispatcher:
    """PriorityQueue 기반 단일 consumer — 모드별(real/mock) 싱글턴.

    모든 KIS REST 요청이 이 디스패처를 통과하여 순차 발사되며,
    min_interval + Redis sliding window로 rate limit을 보장한다.
    """

    _instances: dict[str, "_RequestDispatcher"] = {}

    def __init__(self, mode: str, min_interval: float, redis_client: aioredis.Redis | None) -> None:
        self._mode = mode
        self._min_interval = min_interval
        self._redis = redis_client
        self._rate_limit = get_rate_limit_per_sec(mode == "real")
        # asyncio.PriorityQueue — (priority, sequence, future, coro_factory)
        self._queue: asyncio.PriorityQueue = asyncio.PriorityQueue()
        self._seq = 0  # FIFO 보장 (동일 우선순위 내)
        self._consumer_task: asyncio.Task | None = None
        self._last_request_time: float = 0.0

    @classmethod
    def get_or_create(cls, mode: str, is_real: bool, redis_client: aioredis.Redis | None) -> "_RequestDispatcher":
        """모드별 싱글턴 반환. 이벤트 루프 변경 시 재생성."""
        instance = cls._instances.get(mode)
        if instance is not None:
            # consumer_task가 다른 루프에서 생성됐으면 재생성
            try:
                loop = asyncio.get_running_loop()
                if instance._consumer_task is not None and instance._consumer_task.get_loop() is not loop:
                    instance = None
            except RuntimeError:
                instance = None

        if instance is None:
            min_interval = 1.0 / get_rate_limit_per_sec(is_real)
            instance = cls(mode, min_interval, redis_client)
            cls._instances[mode] = instance

        # Redis 참조 갱신 (재접속 대응)
        if redis_client is not None:
            instance._redis = redis_client

        return instance

    async def submit(
        self,
        priority: RequestPriority,
        coro_factory: Callable[[], Awaitable[dict]],
    ) -> dict:
        """큐에 요청을 넣고 결과를 대기한다."""
        loop = asyncio.get_running_loop()
        future: asyncio.Future[dict] = loop.create_future()
        self._seq += 1
        await self._queue.put((int(priority), self._seq, future, coro_factory))
        self._ensure_consumer()
        return await future

    def _ensure_consumer(self) -> None:
        """consumer 태스크가 없거나 종료됐으면 새로 시작."""
        if self._consumer_task is None or self._consumer_task.done():
            self._consumer_task = asyncio.create_task(self._consume())

    async def _consume(self) -> None:
        """큐에서 하나씩 꺼내 순차 실행. 빈 큐면 종료."""
        while not self._queue.empty():
            _priority, _seq, future, coro_factory = await self._queue.get()
            try:
                # min_interval 보장
                now = time.monotonic()
                elapsed = now - self._last_request_time
                if elapsed < self._min_interval:
                    await asyncio.sleep(self._min_interval - elapsed)

                # Redis sliding window 추가 체크
                await self._redis_sliding_window_wait()

                self._last_request_time = time.monotonic()
                result = await coro_factory()
                if not future.done():
                    future.set_result(result)
            except Exception as exc:
                if not future.done():
                    future.set_exception(exc)

    async def _redis_sliding_window_wait(self) -> None:
        """Redis INCR 기반 초당 호출 수 체크. 초과 시 다음 초까지 sleep."""
        if self._redis is None:
            return
        try:
            unix_sec = int(time.time())
            key = f"kis:rate:{self._mode}:{unix_sec}"
            count = await self._redis.incr(key)
            if count == 1:
                await self._redis.expire(key, 2)
            if count > self._rate_limit:
                # 다음 초까지 대기
                wait = 1.0 - (time.time() - unix_sec)
                if wait > 0:
                    logger.debug("Redis sliding window 대기", mode=self._mode, count=count, wait_sec=round(wait, 3))
                    await asyncio.sleep(wait)
        except Exception:
            # Redis 장애 시 graceful skip — min_interval만으로 보호
            pass


class KisRestClient:
    """KIS REST API 클라이언트"""

    def __init__(self, auth: KisAuth) -> None:
        self._auth = auth
        self._domain = get_domain(auth.is_real)
        self._http = httpx.AsyncClient(timeout=10.0)

    @property
    def auth(self) -> KisAuth:
        return self._auth

    async def get(
        self,
        path: str,
        tr_id_name: str,
        params: dict[str, Any] | None = None,
        priority: RequestPriority | None = None,
    ) -> dict:
        """GET 요청"""
        return await self._request("GET", path, tr_id_name, params=params, priority=priority)

    async def post(
        self,
        path: str,
        tr_id_name: str,
        body: dict[str, Any] | None = None,
        priority: RequestPriority | None = None,
    ) -> dict:
        """POST 요청"""
        return await self._request("POST", path, tr_id_name, body=body, priority=priority)

    async def _request(
        self,
        method: str,
        path: str,
        tr_id_name: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
        priority: RequestPriority | None = None,
    ) -> dict:
        """공통 API 요청 (Rate Limiting + 자동 헤더 + hashkey + Rate Limit 재시도)"""
        for attempt in range(_MAX_RATE_LIMIT_RETRIES + 1):
            try:
                return await self._dispatch(method, path, tr_id_name, params, body, priority)
            except KisRateLimitedError:
                if attempt >= _MAX_RATE_LIMIT_RETRIES:
                    raise
                backoff = _RATE_LIMIT_BACKOFFS[attempt]
                logger.warning(
                    "KIS Rate Limit 초과, 재시도 대기",
                    path=path,
                    attempt=attempt + 1,
                    max_attempts=_MAX_RATE_LIMIT_RETRIES,
                    backoff_sec=backoff,
                )
                await asyncio.sleep(backoff)
        raise KisRateLimitedError()  # unreachable, for type checker

    async def _dispatch(
        self,
        method: str,
        path: str,
        tr_id_name: str,
        params: dict[str, Any] | None,
        body: dict[str, Any] | None,
        priority: RequestPriority | None,
    ) -> dict:
        """PriorityQueue Dispatcher를 통해 요청 발사"""
        prio = priority if priority is not None else _infer_priority(tr_id_name)
        mode_key = "real" if self._auth.is_real else "mock"
        redis_client = getattr(self._auth, "_redis", None)
        dispatcher = _RequestDispatcher.get_or_create(mode_key, self._auth.is_real, redis_client)

        async def _do_request() -> dict:
            return await self._request_once(method, path, tr_id_name, params, body)

        return await dispatcher.submit(prio, _do_request)

    async def _request_once(
        self,
        method: str,
        path: str,
        tr_id_name: str,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> dict:
        """단일 API 요청 (자동 헤더 + hashkey)"""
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

        stock_code = _extract_stock_code(params, body)
        if stock_code:
            logger.debug("KIS API 요청", method=method, path=path, tr_id=tr_id, stock_code=stock_code)
        else:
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
                path=path,
                status=response.status_code,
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
