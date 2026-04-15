"""텔레그램 알림 모듈"""

import httpx
import structlog

from app.config import settings
from app.worker.trading.executor.risk_manager import COMMISSION_RATE, TAX_RATE

logger = structlog.get_logger()

TELEGRAM_API = "https://api.telegram.org"


async def send_telegram(message: str) -> None:
    """텔레그램 메시지 전송. 실패해도 예외를 발생시키지 않는다."""
    token = settings.telegram_bot_token
    chat_id = settings.telegram_chat_id

    if not token or not chat_id:
        return

    url = f"{TELEGRAM_API}/bot{token}/sendMessage"
    try:
        async with httpx.AsyncClient(timeout=10) as client:
            await client.post(
                url,
                json={
                    "chat_id": chat_id,
                    "text": message,
                    "parse_mode": "HTML",
                },
            )
    except Exception:
        logger.warning("텔레그램 알림 전송 실패", exc_info=True)


async def notify_buy_complete(
    stock_name: str,
    stock_code: str,
    price: int,
    quantity: int,
    strategy_type: str = "",
    trade_reason: str | None = None,
) -> None:
    """매수 체결 시 알림"""
    total = price * quantity
    reason_line = f"\n사유  {trade_reason}" if trade_reason else ""
    strategy_label = f" [{strategy_type}]" if strategy_type else ""

    msg = (
        f"🔵 <b>매수 체결</b>{strategy_label} — {stock_name} ({stock_code})\n"
        f"\n"
        f"매수  {price:,}원 × {quantity:,}주 (총 {total:,}원)"
        f"{reason_line}"
    )
    await send_telegram(msg)


async def notify_trade_complete(
    stock_name: str,
    stock_code: str,
    buy_price: int,
    buy_quantity: int,
    sell_price: int,
    sell_quantity: int,
    strategy_type: str = "",
    trade_reason: str | None = None,
) -> None:
    """매도 체결 시 거래 요약 알림 (수수료·세금 반영)"""
    quantity = sell_quantity
    gross = (sell_price - buy_price) * quantity
    buy_cost = buy_price * quantity * COMMISSION_RATE
    sell_cost = sell_price * quantity * (COMMISSION_RATE + TAX_RATE)
    net_profit = int(gross - buy_cost - sell_cost)
    profit_rate = (net_profit / (buy_price * quantity) * 100) if (buy_price > 0 and quantity > 0) else 0.0

    emoji = "🟢" if net_profit >= 0 else "🔴"
    sign = "+" if net_profit >= 0 else ""
    reason_line = f"\n사유  {trade_reason}" if trade_reason else ""
    strategy_label = f" [{strategy_type}]" if strategy_type else ""

    msg = (
        f"{emoji} <b>매도 체결</b>{strategy_label} — {stock_name} ({stock_code})\n"
        f"\n"
        f"매수  {buy_price:,}원 × {buy_quantity:,}주\n"
        f"매도  {sell_price:,}원 × {sell_quantity:,}주\n"
        f"손익  <b>{sign}{net_profit:,}원 ({sign}{profit_rate:.2f}%)</b>"
        f"{reason_line}"
    )
    await send_telegram(msg)
