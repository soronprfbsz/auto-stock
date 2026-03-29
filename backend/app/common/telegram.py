"""텔레그램 알림 모듈"""

import httpx
import structlog

from app.config import settings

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
            await client.post(url, json={
                "chat_id": chat_id,
                "text": message,
                "parse_mode": "HTML",
            })
    except Exception:
        logger.warning("텔레그램 알림 전송 실패", exc_info=True)


async def notify_buy(
    stock_name: str,
    stock_code: str,
    quantity: int,
    price: int,
    total_amount: int,
) -> None:
    """매수 체결 알림"""
    msg = (
        f"📈 <b>매수 체결</b>\n"
        f"\n"
        f"<b>{stock_name}</b> ({stock_code})\n"
        f"수량: {quantity:,}주\n"
        f"매수가: {price:,}원\n"
        f"총 금액: {total_amount:,}원"
    )
    await send_telegram(msg)


async def notify_sell(
    stock_name: str,
    stock_code: str,
    quantity: int,
    sell_price: int,
    buy_avg_price: int,
    total_amount: int,
) -> None:
    """매도 체결 알림 — 수익/손실 포함"""
    profit = (sell_price - buy_avg_price) * quantity
    profit_rate = ((sell_price - buy_avg_price) / buy_avg_price * 100) if buy_avg_price > 0 else 0.0
    emoji = "🔴" if profit < 0 else "🟢"
    sign = "+" if profit >= 0 else ""

    msg = (
        f"📉 <b>매도 체결</b>\n"
        f"\n"
        f"<b>{stock_name}</b> ({stock_code})\n"
        f"수량: {quantity:,}주\n"
        f"매수가: {buy_avg_price:,}원\n"
        f"매도가: {sell_price:,}원\n"
        f"총 금액: {total_amount:,}원\n"
        f"\n"
        f"{emoji} 수익: <b>{sign}{profit:,}원 ({sign}{profit_rate:.2f}%)</b>"
    )
    await send_telegram(msg)
