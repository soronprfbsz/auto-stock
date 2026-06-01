"""pullback/closing_price/breakout 일봉 반사실(counterfactual) 백테스트.

오버나이트 전략(전일 종가 매수 → 익일 10:00/10:30 강제청산)의 진입 임계값·청산룰·사이징을
일봉 OHLCV로 재구성해 "그 값으로 바꿨다면 손익이 어떻게 됐을지"를 시뮬한다.
strategy-tuning.md §4 정량 근거 산출용. counterfactual_scalping.py 의 일봉 전략 대응물.

auto-stock-api 컨테이너에서 실행 (app 모듈 + KIS + DB 접근):
    docker cp counterfactual_daily.py auto-stock-api:/app/cfd.py
    docker exec -w /app auto-stock-api python cfd.py --universe 200

옵션: --universe N / --start YYYYMMDD / --end YYYYMMDD /
      --strategy pullback|closing_price|breakout|all / --cost 0.0033 /
      --mode mock|real / --optimistic

모델: 청산은 익일 단일 바. 갭(시가)은 정확, 장중은 SL우선 보수, 타임아웃=시가 프록시.
절대 P&L은 보수적 하한 — 용도는 임계값 간 상대 비교. --optimistic 으로 상한(밴드) 확인.

한계: ①진입=완성 일봉(종가≈15:20 호가) 재구현, 스캐너 장중 스냅샷과 미세 차이.
②오전 청산경로 근사. ③유니버스=KOSPI 마스터 상위N(과거 rank API 부재) — 게이트가 자기선택.
④현 마스터 기준 생존편향. ⑤동일 데이터로 임계값 탐색 → 과적합, forward 확인 전 운영 금지.
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
from dataclasses import dataclass
from datetime import datetime, timedelta

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

CAPITAL_PER_TRADE = 2_000_000
ROUND_TRIP_COST_PCT = 0.0033

# 진입 게이트 기본값 = 라이브 strategy_config 운영값 미러 (2026-06-01 조회).
# 진입은 config.scanner.*, 청산은 config.exit_rules.* 에 중첩 저장됨. 코드 하드 기본값과 다름.
ENTRY_DEFAULTS = {
    "pullback": {
        "high_change_min": 0.07,
        "high_change_max": 0.18,
        "pullback_min": 0.05,
        "pullback_max": 0.10,
        "min_trading_value": 50_000_000_000,
        "ma_short": 5,
        "ma_long": 20,
        "max_bearish_candles": 3,
        "min_score": 50.0,
    },
    "closing_price": {
        "volume_ratio_max": 1.0,
        "high_change_min": 0.12,
        "ma_period": 20,
        "min_trading_value": 30_000_000_000,
        "excessive_spike": 0.25,
    },
    "breakout": {
        "min_change_rate": 0.03,
        "max_change_rate": 0.25,
        "volume_ratio_min": 1.5,
        "close_vs_high_min": 0.95,
        "high_lookback": 20,
        "min_trading_value": 50_000_000_000,
    },
}
# 청산 기본값 = 라이브 exit_rules 미러. levels: [(pnl_pct, sell_ratio)], 마지막은 잔여 전량.
EXIT_DEFAULTS = {
    "pullback": {"sl_pct": -0.045, "levels": [(0.02, 0.33), (0.04, 0.33), (0.05, 1.0)]},
    "closing_price": {"sl_pct": -0.05, "levels": [(0.05, 1.0)]},
    "breakout": {"sl_pct": -0.03, "levels": [(0.05, 0.5), (0.10, 1.0)]},
}
STRATEGIES = ("pullback", "closing_price", "breakout")


@dataclass
class DailyCandle:
    date: str
    open: int
    high: int
    low: int
    close: int
    volume: int


@dataclass
class Trade:
    strategy: str
    stock_code: str
    entry_date: str
    entry_price: int
    exit_date: str
    exit_reason: str
    gross_pct: float
    net_pct: float
    gap_pct: float


def _mean(xs) -> float:
    return sum(xs) / len(xs)


def compute_indicators(candles, i, *, ma_windows=(5, 20), bb_period=20, high_lookback=20):
    """candles[i] 진입일 기준 지표. lookback 부족 시 None.
    candles 는 날짜 오름차순. MA/고가/BB 는 직전 N봉(당일 제외) = candles[i-N:i].
    """
    need = max(max(ma_windows, default=1), bb_period, high_lookback, 5)
    if i < need or i < 1:
        return None
    today = candles[i]
    prev_close = candles[i - 1].close
    if prev_close <= 0 or today.high <= 0 or today.close <= 0:
        return None
    ind = {
        "high_change_pct": (today.high - prev_close) / prev_close,
        "pullback_pct": (today.high - today.close) / today.high,
        "change_rate": (today.close - prev_close) / prev_close,
        "volume_ratio": (today.volume / candles[i - 1].volume) if candles[i - 1].volume > 0 else 0.0,
        "close_vs_high": today.close / today.high,
        "trading_value": today.close * today.volume,
        "bearish5": sum(1 for p in candles[i - 5 : i] if p.close < p.open),
    }
    for w in ma_windows:
        ind[f"ma{w}"] = _mean([p.close for p in candles[i - w : i]])
    bb_closes = [p.close for p in candles[i - bb_period : i]]
    bb_mid = _mean(bb_closes)
    bb_std = math.sqrt(_mean([(c - bb_mid) ** 2 for c in bb_closes]))
    ind["bb_lower"] = bb_mid - 2.0 * bb_std
    ind["high_lookback_max"] = max(p.high for p in candles[i - high_lookback : i])
    return ind


def _pullback_score(hc, pb, tv, cfg):
    """라이브 pullback 스캐너 점수 (scanner.py 305-313 미러)."""
    high_score = min(30, (hc - cfg["high_change_min"]) / 0.10 * 30)
    optimal = (cfg["pullback_min"] + cfg["pullback_max"]) / 2
    dev = abs(pb - optimal)
    pullback_score = max(0, 30 - dev / optimal * 30)
    value_score = min(40, (tv / 1e11 - 1) / 4 * 40)
    return high_score + pullback_score + value_score


def entry_pullback(candles, i, cfg):
    ind = compute_indicators(
        candles,
        i,
        ma_windows=(cfg["ma_short"], cfg["ma_long"]),
        bb_period=20,
        high_lookback=20,
    )
    if ind is None:
        return False, {}
    close = candles[i].close
    hc, pb = ind["high_change_pct"], ind["pullback_pct"]
    if ind["trading_value"] < cfg["min_trading_value"]:
        return False, {}
    if not (cfg["high_change_min"] <= hc <= cfg["high_change_max"]):
        return False, {}
    if not (cfg["pullback_min"] <= pb <= cfg["pullback_max"]):
        return False, {}
    if close <= ind[f"ma{cfg['ma_long']}"] or close <= ind[f"ma{cfg['ma_short']}"]:
        return False, {}
    if ind["bearish5"] > cfg["max_bearish_candles"]:
        return False, {}
    if _pullback_score(hc, pb, ind["trading_value"], cfg) < cfg.get("min_score", 0.0):
        return False, {}
    return True, {
        "high_change_pct": hc,
        "pullback_pct": pb,
        "trading_value": ind["trading_value"],
    }


def entry_closing(candles, i, cfg):
    mp = cfg["ma_period"]
    ind = compute_indicators(candles, i, ma_windows=(mp,), bb_period=20, high_lookback=20)
    if ind is None:
        return False, {}
    close = candles[i].close
    hc, vr = ind["high_change_pct"], ind["volume_ratio"]
    if ind["trading_value"] < cfg["min_trading_value"]:
        return False, {}
    if vr > cfg["volume_ratio_max"]:
        return False, {}
    if hc < cfg["high_change_min"]:
        return False, {}
    if close <= ind[f"ma{mp}"]:
        return False, {}
    if hc >= cfg["excessive_spike"]:
        return False, {}
    return True, {
        "high_change_pct": hc,
        "volume_ratio": vr,
        "trading_value": ind["trading_value"],
    }


def entry_breakout(candles, i, cfg):
    ind = compute_indicators(
        candles,
        i,
        ma_windows=(20,),
        bb_period=20,
        high_lookback=cfg["high_lookback"],
    )
    if ind is None:
        return False, {}
    today = candles[i]
    cr, vr = ind["change_rate"], ind["volume_ratio"]
    cvh = ind["close_vs_high"]
    if ind["trading_value"] < cfg["min_trading_value"]:
        return False, {}
    if cr < cfg["min_change_rate"] or cr >= cfg["max_change_rate"]:
        return False, {}
    if vr < cfg["volume_ratio_min"]:
        return False, {}
    if today.high < ind["high_lookback_max"]:
        return False, {}
    if cvh < cfg["close_vs_high_min"]:
        return False, {}
    return True, {
        "change_rate": cr,
        "volume_ratio": vr,
        "close_vs_high": cvh,
        "trading_value": ind["trading_value"],
    }


ENTRY_FUNCS = {
    "pullback": entry_pullback,
    "closing_price": entry_closing,
    "breakout": entry_breakout,
}


def simulate_overnight_exit(entry, nb, sl_pct, levels, optimistic=False):
    """익일 단일 바 청산. 반환 (exit_reason, gross_pct)."""
    open_pnl = (nb.open - entry) / entry
    low_pnl = (nb.low - entry) / entry
    high_pnl = (nb.high - entry) / entry
    final_tp = levels[-1][0]

    if open_pnl <= sl_pct:
        return "gap_stop", open_pnl
    if open_pnl >= final_tp:
        return "gap_tp", open_pnl

    if not optimistic:
        if low_pnl <= sl_pct:
            return "stop_loss", sl_pct
        return "timeout", open_pnl

    # optimistic: 고가로 분할 TP 인정 (원수량 ratio 가중)
    realized = 0.0
    remaining = 1.0
    credited = False
    for idx, (pct, ratio) in enumerate(levels):
        if high_pnl < pct:
            break
        credited = True
        if idx == len(levels) - 1:  # 최종 단계: 잔여 전량
            realized += remaining * pct
            remaining = 0.0
            break
        realized += ratio * pct
        remaining -= ratio
    if remaining > 0:
        if low_pnl <= sl_pct:
            realized += remaining * sl_pct
        else:
            realized += remaining * open_pnl
    reason = "take_profit" if credited else ("stop_loss" if low_pnl <= sl_pct else "timeout")
    return reason, realized


def _min_history(strategy, entry_cfg):
    if strategy == "pullback":
        return max(entry_cfg["ma_long"], 20)
    if strategy == "closing_price":
        return max(entry_cfg["ma_period"], 20)
    return max(entry_cfg["high_lookback"], 20)


def run_backtest(strategy, candles_by_code, entry_cfg, exit_cfg, cost, optimistic):
    entry_fn = ENTRY_FUNCS[strategy]
    sl_pct, levels = exit_cfg["sl_pct"], exit_cfg["levels"]
    need = _min_history(strategy, entry_cfg)
    trades = []
    for code, candles in candles_by_code.items():
        if len(candles) < need + 2:
            continue
        for i in range(need, len(candles) - 1):
            ok, _snap = entry_fn(candles, i, entry_cfg)
            if not ok:
                continue
            entry = candles[i].close
            nb = candles[i + 1]
            if entry <= 0:
                continue
            reason, gross = simulate_overnight_exit(entry, nb, sl_pct, levels, optimistic)
            gap = (nb.open - entry) / entry
            trades.append(
                Trade(
                    strategy=strategy,
                    stock_code=code,
                    entry_date=candles[i].date,
                    entry_price=entry,
                    exit_date=nb.date,
                    exit_reason=reason,
                    gross_pct=gross,
                    net_pct=gross - cost,
                    gap_pct=gap,
                )
            )
    return trades


def summarize(trades):
    n = len(trades)
    if n == 0:
        return {"n": 0, "win_pct": 0.0, "avg_net": 0.0, "sum_net_krw": 0, "reasons": {}}
    wins = sum(1 for t in trades if t.net_pct > 0)
    reasons = {}
    for t in trades:
        reasons[t.exit_reason] = reasons.get(t.exit_reason, 0) + 1
    return {
        "n": n,
        "win_pct": wins / n * 100,
        "avg_net": sum(t.net_pct for t in trades) / n,
        "sum_net_krw": int(sum(t.net_pct * CAPITAL_PER_TRADE for t in trades)),
        "reasons": reasons,
    }


def sweep_entry(strategy, candles_by_code, base_entry_cfg, exit_cfg, param, values, cost, optimistic):
    rows = []
    for v in values:
        cfg = dict(base_entry_cfg, **{param: v})
        trades = run_backtest(strategy, candles_by_code, cfg, exit_cfg, cost, optimistic)
        rows.append({"value": v, **summarize(trades)})
    return rows


def sweep_exit(strategy, candles_by_code, entry_cfg, base_exit_cfg, param, values, cost, optimistic):
    rows = []
    for v in values:
        ecfg = dict(base_exit_cfg, **{param: v})
        trades = run_backtest(strategy, candles_by_code, entry_cfg, ecfg, cost, optimistic)
        rows.append({"value": v, **summarize(trades)})
    return rows


def gap_distribution(trades):
    n = len(trades)
    if n == 0:
        return {"n": 0, "gap_down_pct": 0.0, "buckets": {}}
    buckets = {"<=-5%": 0, "-5~-2%": 0, "-2~0%": 0, "0~2%": 0, ">2%": 0}
    downs = 0
    for t in trades:
        g = t.gap_pct
        if g < 0:
            downs += 1
        if g <= -0.05:
            buckets["<=-5%"] += 1
        elif g <= -0.02:
            buckets["-5~-2%"] += 1
        elif g < 0:
            buckets["-2~0%"] += 1
        elif g < 0.02:
            buckets["0~2%"] += 1
        else:
            buckets[">2%"] += 1
    return {"n": n, "gap_down_pct": downs / n * 100, "buckets": buckets}


def _parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="일봉 반사실 백테스트")
    p.add_argument("--universe", type=int, default=200)
    p.add_argument("--start", type=str, default=None)
    p.add_argument("--end", type=str, default=None)
    p.add_argument("--strategy", choices=(*STRATEGIES, "all"), default="all")
    p.add_argument("--cost", type=float, default=ROUND_TRIP_COST_PCT)
    p.add_argument("--mode", choices=("mock", "real"), default="real")
    p.add_argument("--optimistic", action="store_true")
    return p.parse_args(argv)
