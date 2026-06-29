"""매매 이력 비즈니스 로직"""

import re
from datetime import datetime

from sqlalchemy.ext.asyncio import AsyncSession

from app.common.exceptions import TradeNotFoundError
from app.common.market.timezone import KST
from app.domains.trade.models import Trade
from app.domains.trade.repositories import TradeRepository
from app.worker.trading.executor.risk_manager import COMMISSION_RATE, TAX_RATE

_CODE_PATTERN = re.compile(r"^\d{6}$")


class TradeService:
    def __init__(self, db: AsyncSession, trading_mode: str = "mock") -> None:
        self._repo = TradeRepository(db, trading_mode=trading_mode)
        self._db = db

    async def _load_stock_name_map(self) -> dict[str, str]:
        from app.common.stock.resolver import load_stock_name_map

        return await load_stock_name_map(self._db)

    def _fix_name(self, trade_name: str, stock_code: str, name_map: dict[str, str]) -> str:
        """stock_name이 코드(숫자6자리)이면 stock 테이블에서 보정"""
        if _CODE_PATTERN.match(trade_name) and stock_code in name_map:
            return name_map[stock_code]
        return trade_name

    async def get_paginated(
        self,
        page: int = 1,
        per_page: int = 20,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        stock_code: str | None = None,
        strategy_type: str | None = None,
    ) -> tuple[list[Trade], int]:
        trades, total = await self._repo.find_paginated(
            page,
            per_page,
            from_dt,
            to_dt,
            stock_code,
            strategy_type,
        )
        # stock_name 보정
        name_map = await self._load_stock_name_map()
        for t in trades:
            t.stock_name = self._fix_name(t.stock_name, t.stock_code, name_map)
        return trades, total

    async def get_by_id(self, trade_id: str) -> Trade:
        trade = await self._repo.find_by_id(trade_id)
        if not trade:
            raise TradeNotFoundError()
        return trade

    async def get_stats(
        self,
        period: str = "all",
        strategy_type: str | None = None,
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
    ) -> dict:
        """매매 통계 (LIFO 매칭 기반 승률/수익 계산). from/to 우선, 없으면 period 폴백."""
        if from_dt or to_dt:
            period_filter = TradeRepository.build_date_filter(from_dt, to_dt)
        else:
            period_filter = TradeRepository.build_period_filter(period)
        total_orders = await self._repo.get_filled_count_by_period(period_filter, strategy_type)

        # 전체 거래를 LIFO 매칭
        all_trades = await self._repo.get_filled_trades_by_period(strategy_type=strategy_type)
        matches = self._lifo_match(all_trades)

        # period 필터 적용 (매칭 결과에서)
        if period_filter is not None:
            period_trades = await self._repo.get_filled_trades_by_period(
                period_filter,
                side="sell",
                strategy_type=strategy_type,
            )
            period_sell_times = {t.created_at for t in period_trades}
            matches = [m for m in matches if m.get("created_at") in period_sell_times]

        win_count, loss_count, total_profit, profit_rates = self._calc_profit_stats_from_matches(matches)
        sell_count = win_count + loss_count
        win_rate = (win_count / sell_count * 100) if sell_count > 0 else 0.0
        avg_rate = (sum(profit_rates) / len(profit_rates) * 100) if profit_rates else 0.0
        total_buy_cost = sum(m["buy_price"] * m["quantity"] for m in matches)
        total_profit_rate = (total_profit / total_buy_cost * 100) if total_buy_cost > 0 else 0.0

        # 오늘 통계
        today_orders = await self._repo.get_today_filled_count(strategy_type)
        today_matches = [
            m
            for m in self._lifo_match(all_trades)
            if m.get("created_at") and m["created_at"].date() == datetime.now(KST).date()
        ]
        today_profit = sum(m["profit"] for m in today_matches)
        today_buy_cost = sum(m["buy_price"] * m["quantity"] for m in today_matches)
        today_profit_rate = (today_profit / today_buy_cost * 100) if today_buy_cost > 0 else 0.0

        return {
            "total_trades": sell_count,
            "total_orders": total_orders,
            "win_count": win_count,
            "loss_count": loss_count,
            "win_rate": round(win_rate, 2),
            "total_profit": total_profit,
            "total_profit_rate": round(total_profit_rate, 2),
            "average_profit_rate": round(avg_rate, 2),
            "today_trades": len(today_matches),
            "today_orders": today_orders,
            "today_profit": today_profit,
            "today_profit_rate": round(today_profit_rate, 2),
        }

    async def get_daily_pnl(self, days: int = 30, strategy_type: str | None = None) -> list[dict]:
        """최근 N일간 일별 손익 (LIFO 매칭 기반)"""
        all_trades = await self._repo.get_filled_trades_by_period(strategy_type=strategy_type)
        matches = self._lifo_match(all_trades)
        period_trades = await self._repo.get_daily_trades(days, strategy_type)

        # 날짜별 그룹핑 (KST 기준)
        daily: dict[str, dict] = {}
        for t in period_trades:
            kst_dt = t.created_at.astimezone(KST) if t.created_at else None
            if not kst_dt:
                continue
            date_str = kst_dt.strftime("%Y-%m-%d")
            if date_str not in daily:
                daily[date_str] = {
                    "date": date_str,
                    "trades": 0,
                    "profit": 0,
                    "buy_count": 0,
                    "sell_count": 0,
                }
            daily[date_str]["trades"] += 1
            if t.side == "buy":
                daily[date_str]["buy_count"] += 1
            elif t.side == "sell":
                daily[date_str]["sell_count"] += 1

        # LIFO 매칭 결과를 날짜별로 합산
        for m in matches:
            kst_dt = m["created_at"].astimezone(KST) if m.get("created_at") else None
            if not kst_dt:
                continue
            date_str = kst_dt.strftime("%Y-%m-%d")
            if date_str in daily:
                daily[date_str]["profit"] += m["profit"]

        return sorted(daily.values(), key=lambda x: x["date"])

    async def _resolve_name_via_kis(self, stock_code: str, kis_stock: object) -> str:
        """stock 테이블에도 없는 코드를 KIS로 보정 (성공 시 stock 테이블 백필 → 자가복구)."""
        from app.common.stock.resolver import resolve_stock_name

        return await resolve_stock_name(self._db, stock_code, kis_stock)

    async def get_stats_by_stock(
        self,
        stock_code: str | None = None,
        strategy_type: str | None = None,
        period: str = "all",
        from_dt: datetime | None = None,
        to_dt: datetime | None = None,
        kis_stock: object | None = None,
    ) -> list[dict]:
        """종목+전략별 거래 통계 (LIFO 매칭 기반). from/to 우선, 없으면 period 폴백."""
        if from_dt or to_dt:
            period_filter = TradeRepository.build_date_filter(from_dt, to_dt)
        else:
            period_filter = TradeRepository.build_period_filter(period)
        all_trades = await self._repo.get_filled_trades_by_period(strategy_type=strategy_type)
        matches = self._lifo_match(all_trades)
        name_map = await self._load_stock_name_map()

        if period_filter is not None:
            period_sell_trades = await self._repo.get_filled_trades_by_period(
                period_filter,
                side="sell",
                strategy_type=strategy_type,
            )
            period_sell_ids = {t.id for t in period_sell_trades if getattr(t, "id", None) is not None}
            matches = [m for m in matches if m.get("sell_trade_id") in period_sell_ids]
            period_trades = await self._repo.get_filled_trades_by_period(period_filter, strategy_type=strategy_type)
        else:
            period_trades = all_trades

        # (종목, 전략)별 주문 수 집계
        order_counts: dict[tuple[str, str], dict] = {}
        stock_names: dict[str, str] = {}
        for t in period_trades:
            key = (t.stock_code, t.strategy_type or "")
            if key not in order_counts:
                order_counts[key] = {"total_orders": 0, "buy_count": 0, "sell_count": 0}
            stock_names[t.stock_code] = self._fix_name(t.stock_name, t.stock_code, name_map)
            order_counts[key]["total_orders"] += 1
            if t.side == "buy":
                order_counts[key]["buy_count"] += 1
            elif t.side == "sell":
                order_counts[key]["sell_count"] += 1

        # LIFO 매칭 결과를 (종목, 전략)별로 집계
        grouped: dict[tuple[str, str], list[dict]] = {}
        for m in matches:
            key = (m["stock_code"], m.get("strategy_type") or "")
            grouped.setdefault(key, []).append(m)

        result_list = []
        for (code, strat), ms in grouped.items():
            if code not in stock_names:
                stock_names[code] = name_map.get(code, code)

            win = sum(1 for m in ms if m["profit"] > 0)
            loss = sum(1 for m in ms if m["profit"] <= 0)
            total_profit = sum(m["profit"] for m in ms)
            sell_count = win + loss
            total_qty = sum(m["quantity"] for m in ms) or 1
            total_buy_cost = sum(m["buy_price"] * m["quantity"] for m in ms)
            avg_buy_price = int(sum(m["buy_price"] * m["quantity"] for m in ms) / total_qty)
            avg_sell_price = int(sum(m["sell_price"] * m["quantity"] for m in ms) / total_qty)
            last_sell_at = max(
                (m.get("created_at") for m in ms if m.get("created_at") is not None),
                default=None,
            )
            oc = order_counts.get((code, strat), {})

            result_list.append(
                {
                    "stock_code": code,
                    "stock_name": stock_names.get(code, code),
                    "strategy_type": strat or None,
                    "strategy_types": [strat] if strat else [],
                    "last_sell_at": last_sell_at,
                    "total_orders": oc.get("total_orders", sell_count),
                    "buy_count": oc.get("buy_count", 0),
                    "sell_count": oc.get("sell_count", sell_count),
                    "win_count": win,
                    "loss_count": loss,
                    "total_trades": sell_count,
                    "win_rate": round(win / sell_count * 100, 2) if sell_count > 0 else 0.0,
                    "total_profit": total_profit,
                    "profit_rate": round(total_profit / total_buy_cost * 100, 2) if total_buy_cost > 0 else 0.0,
                    "avg_buy_price": avg_buy_price,
                    "avg_sell_price": avg_sell_price,
                }
            )

        # stock_name이 여전히 코드(숫자6자리)인 종목은 KIS로 보정.
        # (주문 시점 KIS 이름 해석 실패로 trade.stock_name=코드 & stock 테이블 미등록인 경우)
        # resolve_stock_name이 성공하면 stock 테이블에 백필되어 이후 모든 화면이 자가복구된다.
        if kis_stock is not None:
            resolved: dict[str, str] = {}
            for r in result_list:
                code = r["stock_code"]
                if not _CODE_PATTERN.match(r["stock_name"]):
                    continue
                if code not in resolved:
                    resolved[code] = await self._resolve_name_via_kis(code, kis_stock)
                name = resolved[code]
                if name and name != code:
                    r["stock_name"] = name

        result_list.sort(key=lambda x: x["last_sell_at"] or datetime.min, reverse=True)
        if stock_code:
            return [r for r in result_list if r["stock_code"] == stock_code]
        return result_list

    @staticmethod
    def _lifo_match(all_trades: list[Trade]) -> list[dict]:
        """LIFO(후입선출) 매수→매도 쌍 매칭으로 개별 거래 수익 계산.

        부분 매도 시 가장 최근 매수 lot부터 청산한다. 전략이 추가 진입(scale-in) 후
        분할익절할 때 실제로 판 것은 최근 lot이므로, 옛 저가 lot에 매칭해 손익이
        부풀려지는 것을 막는다. 미체결/고아 매수(체결 ack만 남고 실잔고 없는 옛 buy)가
        남아 있어도 최근 실제 lot에 매칭되어 표시 손익이 왜곡되지 않는다.
        종목+전략별 독립 스택으로 매칭하여 전략 간 매수/매도가 섞이지 않음.
        반환: [{"stock_code", "strategy_type", "buy_price", "sell_price", "quantity", "profit", "rate"}, ...]
        """
        from collections import deque

        # (종목, 전략)별 매수 스택 (LIFO)
        buy_queues: dict[tuple[str, str], deque] = {}
        results: list[dict] = []

        sorted_trades = sorted(all_trades, key=lambda t: t.created_at or t.executed_at or datetime.min)

        for t in sorted_trades:
            key = (t.stock_code, t.strategy_type or "")
            if t.side == "buy":
                q = buy_queues.setdefault(key, deque())
                q.append({"price": t.price, "remaining": t.quantity})
            elif t.side == "sell":
                q = buy_queues.get(key, deque())
                sell_remaining = t.quantity
                total_buy_cost_basis = 0.0

                while sell_remaining > 0 and q:
                    buy_lot = q[-1]  # LIFO: 가장 최근 매수 lot부터 청산
                    matched = min(sell_remaining, buy_lot["remaining"])
                    total_buy_cost_basis += buy_lot["price"] * matched
                    buy_lot["remaining"] -= matched
                    sell_remaining -= matched
                    if buy_lot["remaining"] <= 0:
                        q.pop()

                actual_qty = t.quantity - sell_remaining
                if actual_qty <= 0:
                    continue

                avg_buy = total_buy_cost_basis / actual_qty
                gross = (t.price - avg_buy) * actual_qty
                buy_comm = avg_buy * actual_qty * COMMISSION_RATE
                sell_comm = t.price * actual_qty * (COMMISSION_RATE + TAX_RATE)
                profit = gross - buy_comm - sell_comm
                rate = profit / (avg_buy * actual_qty) if avg_buy > 0 else 0.0

                results.append(
                    {
                        "stock_code": t.stock_code,
                        "strategy_type": t.strategy_type,
                        "buy_price": int(avg_buy),
                        "sell_price": t.price,
                        "quantity": actual_qty,
                        "profit": int(profit),
                        "rate": rate,
                        "created_at": t.created_at,
                        "sell_trade_id": t.id,
                        "kis_order_no": getattr(t, "kis_order_no", None),
                    }
                )

        return results

    async def compute_sell_pnl(self, stock_codes: set[str]) -> tuple[dict[str, dict], dict[str, dict]]:
        """매도 거래별 실현손익 맵 — 종목 집합 전체 이력을 LIFO 매칭하여 산출.

        반환: (by_trade_id, by_kis_order_no). 각 값은 {"profit": int, "rate": float}.
        rate는 비율(소수). 전략별 독립 매칭이므로 같은 종목 다른 전략의 매수가 섞이지 않는다.
        """
        if not stock_codes:
            return {}, {}
        trades = await self._repo.get_filled_trades_by_stock_codes(stock_codes)
        matches = self._lifo_match(trades)
        by_trade_id: dict[str, dict] = {}
        by_kis_order_no: dict[str, dict] = {}
        for m in matches:
            pnl = {"profit": m["profit"], "rate": m["rate"]}
            if m.get("sell_trade_id"):
                by_trade_id[m["sell_trade_id"]] = pnl
            if m.get("kis_order_no"):
                by_kis_order_no[m["kis_order_no"]] = pnl
        return by_trade_id, by_kis_order_no

    @staticmethod
    def _calc_profit_stats_from_matches(matches: list[dict]) -> tuple[int, int, int, list[float]]:
        """LIFO 매칭 결과에서 승/패/수익/수익률 집계"""
        win = sum(1 for m in matches if m["profit"] > 0)
        loss = sum(1 for m in matches if m["profit"] <= 0)
        total_profit = sum(m["profit"] for m in matches)
        rates = [m["rate"] for m in matches]
        return win, loss, total_profit, rates
