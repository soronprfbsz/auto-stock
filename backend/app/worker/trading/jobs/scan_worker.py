"""수동 스캔 비동기 워커 — Redis Pub/Sub으로 스캔 요청을 수신하여 엔진 프로세스에서 실행.

API 서버(routers.py)에서 `scan:request` 채널로 task_id를 publish하면,
이 리스너가 Redis에 저장된 task 정보를 읽어 스캔을 실행하고 결과를 저장한다.
"""

import asyncio
import json
import traceback

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

logger = structlog.get_logger()

SCAN_REQUEST_CHANNEL = "scan:request"
SCAN_TASK_KEY_PREFIX = "scan:task:"
SCAN_TASK_TTL = 600  # 10분


async def scan_request_listener(redis: aioredis.Redis, db_factory) -> None:
    """Redis Pub/Sub `scan:request` 구독. 요청 수신 시 스캔 실행."""
    pubsub = redis.pubsub()
    await pubsub.subscribe(SCAN_REQUEST_CHANNEL)
    try:
        async for message in pubsub.listen():
            if message["type"] != "message":
                continue
            task_id = message["data"]
            if isinstance(task_id, bytes):
                task_id = task_id.decode()
            logger.info("스캔 요청 수신", task_id=task_id)
            try:
                await _execute_scan(redis, db_factory, task_id)
            except Exception:
                logger.exception("스캔 실행 실패", task_id=task_id)
                await _update_task_status(redis, task_id, "failed", error=traceback.format_exc()[-500:])
    except asyncio.CancelledError:
        pass
    finally:
        await pubsub.unsubscribe(SCAN_REQUEST_CHANNEL)
        await pubsub.aclose()


async def _execute_scan(
    redis: aioredis.Redis,
    db_factory,
    task_id: str,
) -> None:
    """task 정보를 Redis에서 읽고, 전략별 스캔 함수를 호출한 뒤 결과를 저장."""
    task_key = f"{SCAN_TASK_KEY_PREFIX}{task_id}"
    raw = await redis.get(task_key)
    if not raw:
        logger.warning("스캔 태스크 정보 없음 (만료?)", task_id=task_id)
        return

    task_data = json.loads(raw)
    strategy_type = task_data["strategy_type"]
    config = task_data["config"]
    config_id = task_data["config_id"]

    await _update_task_status(redis, task_id, "running")

    # 전략별 스캔 라우팅 — routers.py의 _run_*_scan 함수를 재사용
    async with db_factory() as db:
        result = await _route_scan(db, redis, strategy_type, config)

    # 결과 저장
    await _update_task_status(redis, task_id, "completed", result=result)
    logger.info(
        "스캔 완료",
        task_id=task_id,
        strategy_type=strategy_type,
        config_id=config_id,
        count=result.get("count", 0),
    )


async def _route_scan(
    db: AsyncSession,
    redis: aioredis.Redis,
    strategy_type: str,
    config: dict,
) -> dict:
    """전략 타입에 따라 적절한 스캔 함수를 호출하고 dict로 반환."""
    if strategy_type == "swing_rsi_momentum":
        from app.domains.setting.routers import _run_rsi_scan

        scan_resp = await _run_rsi_scan(db, redis, config)
    elif strategy_type == "swing_ma20_pullback":
        from app.domains.setting.routers import _run_ma20_pullback_scan

        scan_resp = await _run_ma20_pullback_scan(db, redis, config)
    elif strategy_type == "swing":
        from app.domains.setting.routers import _run_disclosure_scan

        scan_resp = await _run_disclosure_scan(db, redis, config)
    elif strategy_type in ("closing_price", "breakout"):
        from app.domains.setting.routers import _run_closing_scan

        scan_resp = await _run_closing_scan(db, redis, config, strategy_type)
    elif strategy_type == "pullback":
        from app.domains.setting.routers import _run_pullback_scan

        scan_resp = await _run_pullback_scan(db, redis, config)
    else:
        raise ValueError(f"스캔을 지원하지 않는 전략입니다: {strategy_type}")

    return scan_resp.model_dump(by_alias=True)


async def _update_task_status(
    redis: aioredis.Redis,
    task_id: str,
    status: str,
    result: dict | None = None,
    error: str | None = None,
) -> None:
    """Redis에 태스크 상태를 갱신."""
    task_key = f"{SCAN_TASK_KEY_PREFIX}{task_id}"
    raw = await redis.get(task_key)
    if not raw:
        return
    task_data = json.loads(raw)
    task_data["status"] = status
    if result is not None:
        task_data["result"] = result
    if error is not None:
        task_data["error"] = error
    await redis.setex(task_key, SCAN_TASK_TTL, json.dumps(task_data))
