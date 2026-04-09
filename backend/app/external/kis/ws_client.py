"""한국투자증권 WebSocket 클라이언트 (실시간 시세 수신)"""

import asyncio
import json
from collections.abc import Callable, Coroutine
from typing import Any

import structlog
import websockets

from app.external.kis.auth import KisAuth
from app.external.kis.constants import MAX_WS_SUBSCRIPTIONS, WS_TR_ID, get_ws_url

logger = structlog.get_logger().bind(strategy="ws_client")


class KisWebSocketClient:
    """KIS WebSocket 클라이언트"""

    def __init__(self, auth: KisAuth) -> None:
        self._auth = auth
        self._ws_url = get_ws_url(auth.is_real)
        self._ws = None
        self._subscriptions: set[str] = set()  # "tr_id|stock_code" 형태
        self._is_connected = False
        self._on_message_callback: Callable[[dict], Coroutine[Any, Any, None]] | None = None
        self._reconnect_delay = 1.0
        self._max_reconnect_delay = 60.0

    async def connect(self, on_message: Callable[[dict], Coroutine[Any, Any, None]]) -> None:
        """WebSocket 연결 및 메시지 수신 루프"""
        self._on_message_callback = on_message

        while True:
            try:
                # 매 재연결마다 approval key를 새로 발급받아 만료 키 사용 방지
                approval_key = await self._auth.get_approval_key()

                async with websockets.connect(self._ws_url, ping_interval=30) as ws:
                    self._ws = ws
                    self._is_connected = True
                    logger.info("KIS WebSocket 연결 성공", url=self._ws_url)

                    # 기존 구독 복원
                    for sub_key in list(self._subscriptions):
                        tr_id, stock_code = sub_key.split("|")
                        await self._send_subscribe(ws, tr_id, stock_code, approval_key)

                    # 메시지 수신 루프 — 데이터를 정상 수신하면 backoff 리셋
                    async for message in ws:
                        self._reconnect_delay = 1.0
                        await self._handle_message(str(message))

            except websockets.ConnectionClosed as e:
                logger.warning("KIS WebSocket 연결 끊김, 재연결 시도", code=e.code, reason=e.reason)
            except Exception as e:
                logger.error("KIS WebSocket 오류", error=str(e))
            finally:
                self._is_connected = False
                self._ws = None

            # Exponential backoff 재연결
            logger.info("WebSocket 재연결 대기", delay_sec=self._reconnect_delay)
            await asyncio.sleep(self._reconnect_delay)
            self._reconnect_delay = min(self._reconnect_delay * 2, self._max_reconnect_delay)

    async def close(self) -> None:
        """WebSocket 연결 종료"""
        self._is_connected = False
        if self._ws:
            try:
                await self._ws.close()
            except Exception:
                pass
            self._ws = None

    async def subscribe(self, stock_code: str, data_type: str = "tick") -> bool:
        """종목 구독 (최대 40종목)"""
        tr_id = WS_TR_ID.get(data_type, WS_TR_ID["tick"])
        sub_key = f"{tr_id}|{stock_code}"

        if sub_key in self._subscriptions:
            return True

        if len(self._subscriptions) >= MAX_WS_SUBSCRIPTIONS:
            logger.warning("WebSocket 최대 구독 수 초과", max=MAX_WS_SUBSCRIPTIONS)
            return False

        self._subscriptions.add(sub_key)

        if self._is_connected and self._ws:
            approval_key = await self._auth.get_approval_key()
            await self._send_subscribe(self._ws, tr_id, stock_code, approval_key)

        return True

    async def unsubscribe(self, stock_code: str, data_type: str = "tick") -> None:
        """종목 구독 해제"""
        tr_id = WS_TR_ID.get(data_type, WS_TR_ID["tick"])
        sub_key = f"{tr_id}|{stock_code}"
        self._subscriptions.discard(sub_key)

        if self._is_connected and self._ws:
            approval_key = await self._auth.get_approval_key()
            await self._send_unsubscribe(self._ws, tr_id, stock_code, approval_key)

    @property
    def is_connected(self) -> bool:
        return self._is_connected

    @property
    def subscription_count(self) -> int:
        return len(self._subscriptions)

    # --- Private ---

    async def _send_subscribe(self, ws, tr_id: str, stock_code: str, approval_key: str) -> None:
        """구독 요청 전송"""
        msg = json.dumps(
            {
                "header": {"approval_key": approval_key, "custtype": "P", "tr_type": "1", "content-type": "utf-8"},
                "body": {"input": {"tr_id": tr_id, "tr_key": stock_code}},
            }
        )
        await ws.send(msg)
        logger.info("WebSocket 구독", tr_id=tr_id, stock_code=stock_code)

    async def _send_unsubscribe(self, ws, tr_id: str, stock_code: str, approval_key: str) -> None:
        """구독 해제 요청 전송"""
        msg = json.dumps(
            {
                "header": {"approval_key": approval_key, "custtype": "P", "tr_type": "2", "content-type": "utf-8"},
                "body": {"input": {"tr_id": tr_id, "tr_key": stock_code}},
            }
        )
        await ws.send(msg)
        logger.info("WebSocket 구독 해제", tr_id=tr_id, stock_code=stock_code)

    async def _handle_message(self, raw_message: str) -> None:
        """수신 메시지 파싱 및 콜백 호출"""
        if not self._on_message_callback:
            return

        # KIS WebSocket 메시지는 | 로 구분된 텍스트 또는 JSON
        if raw_message.startswith("{"):
            # JSON 형식 (연결 확인, 에러 등)
            data = json.loads(raw_message)
            header = data.get("header", {})
            if header.get("tr_id") == "PINGPONG":
                return  # PING/PONG 무시
            # 구독 응답·에러 등 JSON 메시지 로깅
            tr_id = header.get("tr_id", "")
            msg_cd = data.get("body", {}).get("msg_cd", header.get("msg_cd", ""))
            msg1 = data.get("body", {}).get("msg1", header.get("msg1", ""))
            logger.info("KIS WebSocket 메시지", tr_id=tr_id, msg_cd=msg_cd, msg1=msg1)
            return

        # | 구분 텍스트 (실시간 데이터)
        parts = raw_message.split("|")
        if len(parts) < 4:
            return

        tr_id = parts[1]
        body = parts[3]

        parsed = self._parse_tick_data(tr_id, body)
        if parsed:
            await self._on_message_callback(parsed)

    def _parse_tick_data(self, tr_id: str, body: str) -> dict | None:
        """체결가 데이터 파싱"""
        fields = body.split("^")

        if tr_id == WS_TR_ID["tick"] and len(fields) >= 20:
            current_price = int(fields[2])
            return {
                "type": "tick",
                "stock_code": fields[0],
                "time": fields[1],
                "current_price": current_price,
                "change_sign": fields[3],
                "change_price": int(fields[4]),
                "change_rate": float(fields[5]),
                "high_price": int(fields[8]) if fields[8] else current_price,
                "low_price": int(fields[9]) if fields[9] else current_price,
                "volume": int(fields[12]),
                "accumulated_volume": int(fields[13]),
            }

        if tr_id == WS_TR_ID["asking"] and len(fields) >= 40:
            return {
                "type": "asking",
                "stock_code": fields[0],
                "time": fields[1],
                "ask_price_1": int(fields[3]),
                "bid_price_1": int(fields[13]),
            }

        return None
