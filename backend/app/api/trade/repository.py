"""매매 이력 DB 접근"""

from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.trade.model import Trade
from app.worker.engine.executor.risk_manager import COMMISSION_RATE, TAX_RATE


class TradeRepository:
    def __init__(self, db: AsyncSession) -> None:
        self._db = db

    async def find_paginated(
        self, page: int = 1, per_page: int = 20,
        from_dt: datetime | None = None, to_dt: datetime | None = None,
    ) -> tuple[list[Trade], int]:
        query = select(Trade).order_by(Trade.created_at.desc())
        count_query = select(func.count()).select_from(Trade)

        if from_dt:
            query = query.where(Trade.created_at >= from_dt)
            count_query = count_query.where(Trade.created_at >= from_dt)
        if to_dt:
            query = query.where(Trade.created_at < to_dt)
            count_query = count_query.where(Trade.created_at < to_dt)

        total = (await self._db.execute(count_query)).scalar() or 0
        query = query.offset((page - 1) * per_page).limit(per_page)
        result = await self._db.execute(query)
        return list(result.scalars().all()), total

    async def find_by_id(self, trade_id: str) -> Trade | None:
        result = await self._db.execute(select(Trade).where(Trade.id == trade_id))
        return result.scalar_one_or_none()

    async def get_stats(self, period: str = "all") -> dict:
        filled_filter = Trade.status == "filled"
        period_filter = self._build_period_filter(period)

        base_filters = [filled_filter]
        if period_filter is not None:
            base_filters.append(period_filter)

        # 전체 체결 거래 수
        total = (
            await self._db.execute(
                select(func.count()).select_from(Trade).where(*base_filters)
            )
        ).scalar() or 0

        # sell 거래 목록 조회 (수익 계산 기준)
        sell_result = await self._db.execute(
            select(Trade).where(*base_filters, Trade.side == "sell")
        )
        sell_trades = list(sell_result.scalars().all())

        # 종목별 buy 평균가 조회 (체결된 buy 전체 — period 무관)
        buy_avg_result = await self._db.execute(
            select(
                Trade.stock_code,
                func.avg(Trade.price).label("avg_buy_price"),
            )
            .where(Trade.status == "filled", Trade.side == "buy")
            .group_by(Trade.stock_code)
        )
        buy_avg_map: dict[str, float] = {
            row.stock_code: float(row.avg_buy_price) for row in buy_avg_result.all()
        }

        # 수익/손실 계산
        win_count = 0
        loss_count = 0
        total_profit = 0
        profit_rates: list[float] = []

        for sell in sell_trades:
            avg_buy = buy_avg_map.get(sell.stock_code)
            if avg_buy is None:
                continue
            # 거래 비용 반영: 매수·매도 수수료 + 매도 세금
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

        sell_count = win_count + loss_count
        win_rate = (win_count / sell_count * 100) if sell_count > 0 else 0.0
        average_profit_rate = (
            (sum(profit_rates) / len(profit_rates) * 100)
            if profit_rates
            else 0.0
        )

        # 오늘 통계
        today_start = datetime.now(timezone.utc).replace(
            hour=0, minute=0, second=0, microsecond=0,
        )
        today_trades = (
            await self._db.execute(
                select(func.count())
                .select_from(Trade)
                .where(filled_filter, Trade.created_at >= today_start)
            )
        ).scalar() or 0

        today_sell_result = await self._db.execute(
            select(Trade).where(
                filled_filter,
                Trade.side == "sell",
                Trade.created_at >= today_start,
            )
        )
        today_profit = 0
        for sell in today_sell_result.scalars().all():
            avg_buy = buy_avg_map.get(sell.stock_code)
            if avg_buy is not None:
                gross = (sell.price - avg_buy) * sell.quantity
                buy_c = avg_buy * sell.quantity * COMMISSION_RATE
                sell_c = sell.price * sell.quantity * (COMMISSION_RATE + TAX_RATE)
                cost = buy_c + sell_c
                today_profit += int(gross - cost)

        # AI 정확도: buy 판단 -> 매수 -> 해당 종목 매도 시 수익인 비율
        ai_accuracy = await self._calc_ai_accuracy()

        return {
            "total_trades": total,
            "win_count": win_count,
            "loss_count": loss_count,
            "win_rate": round(win_rate, 2),
            "total_profit": total_profit,
            "average_profit_rate": round(average_profit_rate, 2),
            "today_trades": today_trades,
            "today_profit": today_profit,
            "ai_accuracy": round(ai_accuracy, 2),
        }

    async def _calc_ai_accuracy(self) -> float:
        """AI buy 판단 중 실제 수익을 낸 비율을 계산한다."""
        # ai_decision_id가 있는 buy 거래 조회
        ai_buy_result = await self._db.execute(
            select(Trade).where(
                Trade.status == "filled",
                Trade.side == "buy",
                Trade.ai_decision_id.isnot(None),
            )
        )
        ai_buy_trades = list(ai_buy_result.scalars().all())

        if not ai_buy_trades:
            return 0.0

        # 종목별 sell 평균가
        sell_avg_result = await self._db.execute(
            select(
                Trade.stock_code,
                func.avg(Trade.price).label("avg_sell_price"),
            )
            .where(Trade.status == "filled", Trade.side == "sell")
            .group_by(Trade.stock_code)
        )
        sell_avg_map: dict[str, float] = {
            row.stock_code: float(row.avg_sell_price) for row in sell_avg_result.all()
        }

        profitable_count = 0
        evaluated_count = 0
        for buy in ai_buy_trades:
            avg_sell = sell_avg_map.get(buy.stock_code)
            if avg_sell is None:
                continue
            evaluated_count += 1
            if avg_sell > buy.price:
                profitable_count += 1

        return (profitable_count / evaluated_count * 100) if evaluated_count > 0 else 0.0

    async def get_daily_pnl(self, days: int = 30) -> list[dict]:
        """최근 N일간 일별 손익"""
        cutoff = datetime.now(timezone.utc) - timedelta(days=days)
        result = await self._db.execute(
            select(Trade)
            .where(Trade.status == "filled", Trade.created_at >= cutoff)
            .order_by(Trade.created_at)
        )
        trades = list(result.scalars().all())

        # 종목별 buy 평균가
        buy_avg_result = await self._db.execute(
            select(
                Trade.stock_code,
                func.avg(Trade.price).label("avg_buy_price"),
            )
            .where(Trade.status == "filled", Trade.side == "buy")
            .group_by(Trade.stock_code)
        )
        buy_avg_map: dict[str, float] = {
            row.stock_code: float(row.avg_buy_price) for row in buy_avg_result.all()
        }

        # 날짜별 그룹핑 (KST 기준)
        daily: dict[str, dict] = {}
        for t in trades:
            # UTC -> KST 변환 후 날짜 추출
            kst_dt = t.created_at + timedelta(hours=9) if t.created_at else None
            if not kst_dt:
                continue
            date_str = kst_dt.strftime("%Y-%m-%d")
            if date_str not in daily:
                daily[date_str] = {"date": date_str, "trades": 0, "profit": 0, "buy_count": 0, "sell_count": 0}

            daily[date_str]["trades"] += 1
            if t.side == "buy":
                daily[date_str]["buy_count"] += 1
            elif t.side == "sell":
                daily[date_str]["sell_count"] += 1
                avg_buy = buy_avg_map.get(t.stock_code)
                if avg_buy is not None:
                    gross = (t.price - avg_buy) * t.quantity
                    buy_cost = avg_buy * t.quantity * COMMISSION_RATE
                    sell_cost = t.price * t.quantity * (COMMISSION_RATE + TAX_RATE)
                    daily[date_str]["profit"] += int(gross - buy_cost - sell_cost)

        return sorted(daily.values(), key=lambda x: x["date"])

    async def get_stats_by_stock(self) -> list[dict]:
        """종목별 거래 통계"""
        # 전체 체결 거래 조회
        result = await self._db.execute(
            select(Trade).where(Trade.status == "filled")
        )
        trades = list(result.scalars().all())

        # 종목별 buy 평균가
        buy_avg_result = await self._db.execute(
            select(
                Trade.stock_code,
                func.avg(Trade.price).label("avg_buy_price"),
            )
            .where(Trade.status == "filled", Trade.side == "buy")
            .group_by(Trade.stock_code)
        )
        buy_avg_map: dict[str, float] = {
            row.stock_code: float(row.avg_buy_price) for row in buy_avg_result.all()
        }

        # 종목별 집계
        stocks: dict[str, dict] = {}
        for t in trades:
            if t.stock_code not in stocks:
                stocks[t.stock_code] = {
                    "stock_code": t.stock_code,
                    "stock_name": t.stock_name,
                    "total_trades": 0,
                    "win_count": 0,
                    "loss_count": 0,
                    "total_profit": 0,
                }
            entry = stocks[t.stock_code]
            entry["total_trades"] += 1

            if t.side == "sell":
                avg_buy = buy_avg_map.get(t.stock_code)
                if avg_buy is not None:
                    gross = (t.price - avg_buy) * t.quantity
                    buy_cost = avg_buy * t.quantity * COMMISSION_RATE
                    sell_cost = t.price * t.quantity * (COMMISSION_RATE + TAX_RATE)
                    profit = int(gross - buy_cost - sell_cost)
                    entry["total_profit"] += profit
                    if profit > 0:
                        entry["win_count"] += 1
                    else:
                        entry["loss_count"] += 1

        # 승률 계산
        result_list = []
        for entry in stocks.values():
            sell_count = entry["win_count"] + entry["loss_count"]
            entry["win_rate"] = round(entry["win_count"] / sell_count * 100, 2) if sell_count > 0 else 0.0
            result_list.append(entry)

        return sorted(result_list, key=lambda x: x["total_profit"], reverse=True)

    @staticmethod
    def _build_period_filter(period: str):
        """기간 필터 조건을 반환한다. 'all'이면 None."""
        now = datetime.now(timezone.utc)
        if period == "today":
            start = now.replace(hour=0, minute=0, second=0, microsecond=0)
        elif period == "week":
            start = (now - timedelta(days=7)).replace(
                hour=0, minute=0, second=0, microsecond=0,
            )
        elif period == "month":
            start = (now - timedelta(days=30)).replace(
                hour=0, minute=0, second=0, microsecond=0,
            )
        else:
            return None
        return Trade.created_at >= start
