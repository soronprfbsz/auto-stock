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
        # 지속 실패(KIS 장애·IP 차단) 시 60초 간격 재시도가 수십 시간 누적되면
        # KIS abnormal-traffic 차단을 유발한다 → 상한을 300초로 높여 무의미 재시도 절감.
        self._max_reconnect_delay = 300.0

    async def connect(
        self,
        on_message: Callable[[dict], Coroutine[Any, Any, None]],
        should_continue: Callable[[], bool] | None = None,
    ) -> None:
        """WebSocket 연결 및 메시지 수신 루프.

        should_continue: 매 (재)연결 시도 전에 호출. False 면 루프를 종료하고 return 한다.
            장외·비영업일에 connect() 내부 무한 재접속 루프가 24/7 KIS 에 접촉하는 것을
            막고, 재개는 상위 루프(_ws_receive_loop)의 장시간 게이팅에 위임한다.
            None(기본)이면 기존처럼 무한 재접속.
        """
        self._on_message_callback = on_message

        while True:
            if should_continue is not None and not should_continue():
                logger.info("WebSocket 연결 루프 종료 (장외/비활성) — 상위 루프가 재개 관리")
                return
            try:
                # approval key 는 get_approval_key() 가 Redis 24h 캐시·실패 백오프로 보호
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
                logger.error("KIS WebSocket 오류", error=f"{type(e).__name__}: {e}")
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
        """체결가 / 호가 데이터 파싱.

        H0STCNT0 (체결) 필드 매핑 (KIS 공식):
            0: 종목코드, 1: 체결시각, 2: 현재가, 3: 전일대비부호, 4: 전일대비, 5: 등락률,
            6: VWAP, 7: 시가, 8: 고가, 9: 저가, 10: 매도호가1, 11: 매수호가1,
            12: 체결거래량, 13: 누적거래량, 14: 누적거래대금,
            15: 매도체결건수, 16: 매수체결건수, 17: 순매수체결건수,
            18: 체결강도, 19: 총매도수량, 20: 총매수수량, 21: 체결구분(1매수/5매도)

        H0STASP0 (호가) 필드 매핑 (KIS 공식):
            0: 종목코드, 1: 영업시간, 2: 시간구분,
            3~12: 매도호가 1~10, 13~22: 매수호가 1~10,
            23~32: 매도호가잔량 1~10, 33~42: 매수호가잔량 1~10,
            43: 총매도잔량, 44: 총매수잔량
        """
        fields = body.split("^")

        if tr_id == WS_TR_ID["tick"] and len(fields) >= 22:
            current_price = int(fields[2])

            def _int(i: int) -> int:
                return int(fields[i]) if i < len(fields) and fields[i] else 0

            def _float(i: int) -> float:
                return float(fields[i]) if i < len(fields) and fields[i] else 0.0

            return {
                "type": "tick",
                "stock_code": fields[0],
                "time": fields[1],
                "current_price": current_price,
                "change_sign": fields[3],
                "change_price": _int(4),
                "change_rate": _float(5),
                "open_price": _int(7) or current_price,
                "high_price": _int(8) or current_price,
                "low_price": _int(9) or current_price,
                "volume": _int(12),
                "accumulated_volume": _int(13),
                "accumulated_trade_value": _int(14),
                "sell_count": _int(15),
                "buy_count": _int(16),
                "net_buy_count": _int(17),
                "execution_strength": _float(18),
                "total_sell_qty": _int(19),
                "total_buy_qty": _int(20),
                "trade_sign": fields[21] if len(fields) > 21 else "",
            }

        if tr_id == WS_TR_ID["asking"] and len(fields) >= 45:

            def _a(i: int) -> int:
                return int(fields[i]) if fields[i] else 0

            return {
                "type": "asking",
                "stock_code": fields[0],
                "time": fields[1],
                "ask_prices": [_a(3 + k) for k in range(10)],
                "bid_prices": [_a(13 + k) for k in range(10)],
                "ask_qtys": [_a(23 + k) for k in range(10)],
                "bid_qtys": [_a(33 + k) for k in range(10)],
                "total_ask_qty": _a(43),
                "total_bid_qty": _a(44),
                # 하위 호환용 (기존 소비자)
                "ask_price_1": _a(3),
                "bid_price_1": _a(13),
            }

        return None
