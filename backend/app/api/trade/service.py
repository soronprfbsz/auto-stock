"""매매 이력 비즈니스 로직"""

from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.stock.model import WatchedStock
from app.api.trade.model import Trade
from app.api.trade.repository import TradeRepository
from app.common.exception import TradeNotFoundError
from app.worker.engine.executor.risk_manager import COMMISSION_RATE, TAX_RATE


class TradeService:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db
        self._repo = TradeRepository(db)
        self._name_cache: dict[str, str] | None = None

    async def _get_stock_name_map(self) -> dict[str, str]:
        """WatchedStock에서 종목코드→종목명 매핑 (세션 내 캐시)"""
        if self._name_cache is None:
            result = await self._db.execute(
                select(WatchedStock.stock_code, WatchedStock.stock_name)
            )
            self._name_cache = {r.stock_code: r.stock_name for r in result.all()}
        return self._name_cache

    def _fix_name(self, trade: Trade, name_map: dict[str, str]) -> None:
        """stock_name이 stock_code와 같으면 보정"""
        if trade.stock_name == trade.stock_code:
            correct = name_map.get(trade.stock_code)
            if correct:
                trade.stock_name = correct

    async def get_paginated(
        self, page: int = 1, per_page: int = 20,
        from_dt: datetime | None = None, to_dt: datetime | None = None,
    ) -> tuple[list[Trade], int]:
        trades, total = await self._repo.find_paginated(page, per_page, from_dt, to_dt)
        name_map = await self._get_stock_name_map()
        for t in trades:
            self._fix_name(t, name_map)
        return trades, total

    async def get_by_id(self, trade_id: str) -> Trade:
        trade = await self._repo.find_by_id(trade_id)
        if not trade:
            raise TradeNotFoundError()
        name_map = await self._get_stock_name_map()
        self._fix_name(trade, name_map)
        return trade

    async def get_stats(self, period: str = "all") -> dict:
        """매매 통계 (승률/수익 계산)"""
        period_filter = TradeRepository.build_period_filter(period)

        # 전체 체결 주문 수 (buy+sell)
        total_orders = await self._repo.get_filled_count_by_period(period_filter)

        # sell 거래 목록 (수익 계산 기준)
        sell_trades = await self._repo.get_filled_trades_by_period(period_filter, side="sell")

        # 종목별 buy 평균가 (체결된 buy 전체 -- period 무관)
        buy_avg_map = await self._repo.get_buy_avg_prices()

        # 수익/손실 계산
        win_count, loss_count, total_profit, profit_rates = self._calc_profit_stats(
            sell_trades, buy_avg_map,
        )

        # 거래 수 = 완료된 매도 건수 (라운드트립 기준)
        sell_count = win_count + loss_count
        win_rate = (win_count / sell_count * 100) if sell_count > 0 else 0.0
        average_profit_rate = (
            (sum(profit_rates) / len(profit_rates) * 100) if profit_rates else 0.0
        )

        # 오늘 통계
        today_orders = await self._repo.get_today_filled_count()
        today_sell_trades = await self._repo.get_today_sell_trades()
        today_profit = self._calc_total_profit(today_sell_trades, buy_avg_map)

        return {
            "total_trades": sell_count,
            "total_orders": total_orders,
            "win_count": win_count,
            "loss_count": loss_count,
            "win_rate": round(win_rate, 2),
            "total_profit": total_profit,
            "average_profit_rate": round(average_profit_rate, 2),
            "today_trades": len(today_sell_trades),
            "today_orders": today_orders,
            "today_profit": today_profit,
        }

    async def get_daily_pnl(self, days: int = 30) -> list[dict]:
        """최근 N일간 일별 손익"""
        trades = await self._repo.get_daily_trades(days)
        buy_avg_map = await self._repo.get_buy_avg_prices()

        # 날짜별 그룹핑 (KST 기준)
        daily: dict[str, dict] = {}
        for t in trades:
            kst_dt = t.created_at + timedelta(hours=9) if t.created_at else None
            if not kst_dt:
                continue
            date_str = kst_dt.strftime("%Y-%m-%d")
            if date_str not in daily:
                daily[date_str] = {
                    "date": date_str, "trades": 0, "profit": 0,
                    "buy_count": 0, "sell_count": 0,
                }

            daily[date_str]["trades"] += 1
            if t.side == "buy":
                daily[date_str]["buy_count"] += 1
            elif t.side == "sell":
                daily[date_str]["sell_count"] += 1
                avg_buy = buy_avg_map.get(t.stock_code)
                if avg_buy is not None:
                    daily[date_str]["profit"] += self._calc_single_profit(
                        t, avg_buy,
                    )

        return sorted(daily.values(), key=lambda x: x["date"])

    async def get_stats_by_stock(self) -> list[dict]:
        """종목별 거래 통계"""
        trades = await self._repo.get_filled_trades_by_period()
        buy_avg_map = await self._repo.get_buy_avg_prices()
        sell_avg_map = await self._repo.get_sell_avg_prices()
        name_map = await self._get_stock_name_map()

        # 종목별 집계
        stocks: dict[str, dict] = {}
        for t in trades:
            if t.stock_code not in stocks:
                stocks[t.stock_code] = {
                    "stock_code": t.stock_code,
                    "stock_name": name_map.get(t.stock_code, t.stock_name),
                    "total_orders": 0,
                    "buy_count": 0,
                    "sell_count": 0,
                    "win_count": 0,
                    "loss_count": 0,
                    "total_profit": 0,
                }
            entry = stocks[t.stock_code]
            entry["total_orders"] += 1

            if t.side == "buy":
                entry["buy_count"] += 1
            elif t.side == "sell":
                entry["sell_count"] += 1
                avg_buy = buy_avg_map.get(t.stock_code)
                if avg_buy is not None:
                    profit = self._calc_single_profit(t, avg_buy)
                    entry["total_profit"] += profit
                    if profit > 0:
                        entry["win_count"] += 1
                    else:
                        entry["loss_count"] += 1

        # 승률 및 평균가 계산
        result_list = []
        for entry in stocks.values():
            code = entry["stock_code"]
            sell_count = entry["win_count"] + entry["loss_count"]
            entry["total_trades"] = sell_count  # 거래 = 완료된 매도 건
            entry["win_rate"] = (
                round(entry["win_count"] / sell_count * 100, 2) if sell_count > 0 else 0.0
            )
            entry["avg_buy_price"] = int(buy_avg_map.get(code, 0))
            entry["avg_sell_price"] = int(sell_avg_map.get(code, 0))
            result_list.append(entry)

        return sorted(result_list, key=lambda x: x["total_profit"], reverse=True)

    @staticmethod
    def _calc_profit_stats(
        sell_trades: list[Trade], buy_avg_map: dict[str, float],
    ) -> tuple[int, int, int, list[float]]:
        """sell 거래 목록에서 승/패/수익/수익률 계산"""
        win_count = 0
        loss_count = 0
        total_profit = 0
        profit_rates: list[float] = []

        for sell in sell_trades:
            avg_buy = buy_avg_map.get(sell.stock_code)
            if avg_buy is None:
                continue
            gross_profit = (sell.price - avg_buy) * sell.quantity
            buy_cost = avg_buy * sell.quantity * COMMISSION_RATE
            sell_cost = sell.price * sell.quantity * (COMMISSION_RATE + TAX_RATE)
            profit = gross_profit - buy_cost - sell_cost
            total_profit += int(profit)

            rate = profit / (avg_buy * sell.quantity) if avg_buy > 0 else 0.0
            profit_rates.append(rate)

            if profit > 0:
                win_count += 1
            else:
                loss_count += 1

        return win_count, loss_count, total_profit, profit_rates

    @staticmethod
    def _calc_total_profit(
        sell_trades: list[Trade], buy_avg_map: dict[str, float],
    ) -> int:
        """sell 거래 목록의 총 수익 계산"""
        total = 0
        for sell in sell_trades:
            avg_buy = buy_avg_map.get(sell.stock_code)
            if avg_buy is not None:
                gross = (sell.price - avg_buy) * sell.quantity
                buy_cost = avg_buy * sell.quantity * COMMISSION_RATE
                sell_cost = sell.price * sell.quantity * (COMMISSION_RATE + TAX_RATE)
                total += int(gross - buy_cost - sell_cost)
        return total

    @staticmethod
    def _calc_single_profit(trade: Trade, avg_buy: float) -> int:
        """단일 sell 거래의 수익 계산"""
        gross = (trade.price - avg_buy) * trade.quantity
        buy_cost = avg_buy * trade.quantity * COMMISSION_RATE
        sell_cost = trade.price * trade.quantity * (COMMISSION_RATE + TAX_RATE)
        return int(gross - buy_cost - sell_cost)
