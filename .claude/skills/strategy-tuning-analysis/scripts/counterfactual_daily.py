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
import bisect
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
        "max_trading_value": None,  # 확장: 상한 게이트 (None=무제한=현행)
        "ma_short": 5,
        "ma_long": 20,
        "max_bearish_candles": 3,
        "min_score": 50.0,
        "max_realized_vol": None,  # 확장: 진입 직전 실현변동성 상한 (None=off=현행)
    },
    "closing_price": {
        "volume_ratio_max": 1.0,
        "high_change_min": 0.12,
        "ma_period": 20,
        "min_trading_value": 30_000_000_000,
        "max_trading_value": None,
        "excessive_spike": 0.25,
        "max_realized_vol": None,
        "max_ma_gap": None,  # 확장: MA 이격도(close/ma-1) 상한 (None=off=현행). 포물선 과열 차단.
    },
    "breakout": {
        "min_change_rate": 0.03,
        "max_change_rate": 0.25,
        "volume_ratio_min": 1.5,
        "close_vs_high_min": 0.95,
        "high_lookback": 20,
        "min_trading_value": 50_000_000_000,
        "max_trading_value": None,
        "max_realized_vol": None,
    },
}


def _tv_under_cap(trading_value, cfg) -> bool:
    """trading_value 상한 게이트. max_trading_value 가 None(무제한)이면 통과."""
    cap = cfg.get("max_trading_value")
    return cap is None or trading_value <= cap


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
    vol: float = 0.0  # 진입 직전 실현변동성(직전 N봉 종가수익률 stdev). 사이징 입력.


def _mean(xs) -> float:
    return sum(xs) / len(xs)


def _std(xs) -> float:
    if len(xs) < 2:
        return 0.0
    m = _mean(xs)
    return math.sqrt(sum((x - m) ** 2 for x in xs) / len(xs))


def realized_vol(candles, i, lookback=20) -> float:
    """진입일(candles[i]) 직전 lookback봉의 종가-종가 일간수익률 stdev.
    당일 제외(candles[i-lookback:i+1]의 수익률 = 직전 종가들 기반, 룩어헤드 없음).
    표본 부족 시 0.0(=사이징에서 중립 처리)."""
    if i < lookback or i < 1:
        return 0.0
    closes = [candles[j].close for j in range(i - lookback, i + 1)]
    rets = [
        (closes[k] - closes[k - 1]) / closes[k - 1]
        for k in range(1, len(closes))
        if closes[k - 1] > 0
    ]
    return _std(rets)


def compute_indicators(
    candles, i, *, ma_windows=(5, 20), bb_period=20, high_lookback=20
):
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
        "volume_ratio": (today.volume / candles[i - 1].volume)
        if candles[i - 1].volume > 0
        else 0.0,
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
    if not _tv_under_cap(ind["trading_value"], cfg):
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
    ind = compute_indicators(
        candles, i, ma_windows=(mp,), bb_period=20, high_lookback=20
    )
    if ind is None:
        return False, {}
    close = candles[i].close
    hc, vr = ind["high_change_pct"], ind["volume_ratio"]
    if ind["trading_value"] < cfg["min_trading_value"]:
        return False, {}
    if not _tv_under_cap(ind["trading_value"], cfg):
        return False, {}
    if vr > cfg["volume_ratio_max"]:
        return False, {}
    if hc < cfg["high_change_min"]:
        return False, {}
    if close <= ind[f"ma{mp}"]:
        return False, {}
    if hc >= cfg["excessive_spike"]:
        return False, {}
    ma_gap = close / ind[f"ma{mp}"] - 1
    max_gap = cfg.get("max_ma_gap")
    if max_gap is not None and ma_gap > max_gap:
        return False, {}  # 포물선 과열 차단 (오버나이트 갭다운 회피)
    return True, {
        "high_change_pct": hc,
        "volume_ratio": vr,
        "trading_value": ind["trading_value"],
        "ma_gap_pct": ma_gap,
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
    if not _tv_under_cap(ind["trading_value"], cfg):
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
    reason = (
        "take_profit" if credited else ("stop_loss" if low_pnl <= sl_pct else "timeout")
    )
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
            mrv = entry_cfg.get("max_realized_vol")
            if mrv is not None and realized_vol(candles, i) > mrv:
                continue  # 진입 직전 실현변동성 상한 게이트(고변동 갭다운 회피)
            entry = candles[i].close
            nb = candles[i + 1]
            if entry <= 0:
                continue
            reason, gross = simulate_overnight_exit(
                entry, nb, sl_pct, levels, optimistic
            )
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
                    vol=realized_vol(candles, i),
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


def sweep_entry(
    strategy, candles_by_code, base_entry_cfg, exit_cfg, param, values, cost, optimistic
):
    rows = []
    for v in values:
        cfg = dict(base_entry_cfg, **{param: v})
        trades = run_backtest(
            strategy, candles_by_code, cfg, exit_cfg, cost, optimistic
        )
        rows.append({"value": v, **summarize(trades)})
    return rows


def sweep_exit(
    strategy, candles_by_code, entry_cfg, base_exit_cfg, param, values, cost, optimistic
):
    rows = []
    for v in values:
        ecfg = dict(base_exit_cfg, **{param: v})
        trades = run_backtest(
            strategy, candles_by_code, entry_cfg, ecfg, cost, optimistic
        )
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


def _percentile(sorted_xs, q):
    if not sorted_xs:
        return 0.0
    idx = min(len(sorted_xs) - 1, int(q * len(sorted_xs)))
    return sorted_xs[idx]


def risk_conditioned_table(trades, n_buckets=3):
    """진입 실현변동성(vol) 분위로 거래를 나눠 분위별 손익·tail을 본다.
    고변동 분위가 더 나쁘고(worst↓·std↑) gap_down↑이면 = 변동성-역가중(사이징 다운) 정당.
    조건부 분석이라 절대 P&L·유니버스 선택과 무관 — 사이징 레버의 '근거' 섹션."""
    ts = [t for t in trades if t.vol > 0]
    if len(ts) < n_buckets * 2:
        return {"n": len(ts), "buckets": []}
    ts.sort(key=lambda t: t.vol)
    size = len(ts) // n_buckets
    labels = (
        ["저변동", "중변동", "고변동"]
        if n_buckets == 3
        else [f"q{k}" for k in range(n_buckets)]
    )
    rows = []
    for b in range(n_buckets):
        lo = b * size
        hi = len(ts) if b == n_buckets - 1 else (b + 1) * size
        seg = ts[lo:hi]
        nets = [t.net_pct for t in seg]
        downs = sum(1 for t in seg if t.gap_pct < 0)
        rows.append(
            {
                "label": labels[b],
                "n": len(seg),
                "vol_lo": seg[0].vol,
                "vol_hi": seg[-1].vol,
                "win_pct": sum(1 for x in nets if x > 0) / len(seg) * 100,
                "avg_net": _mean(nets),
                "worst_net": min(nets),
                "std_net": _std(nets),
                "gap_down_pct": downs / len(seg) * 100,
            }
        )
    return {"n": len(ts), "buckets": rows}


def _notionals(trades, scheme, cap=2.0, floor=0.5):
    """스킴별 거래당 명목금액(원). 평균=CAPITAL_PER_TRADE 로 정규화해 총 노출(gross)을
    equal 과 동일하게 고정하고 '어디에 더/덜 거나'(분배)만 비교한다 — base_ratio 축소 같은
    전체 스케일 변경과 분리. inverse_vol: 변동성 역가중(cap/floor 클리핑 후 재정규화)."""
    n = len(trades)
    if n == 0:
        return []
    if scheme == "equal":
        return [float(CAPITAL_PER_TRADE)] * n
    if scheme == "inverse_vol":
        vols = [t.vol for t in trades]
        pos = sorted(v for v in vols if v > 0)
        med = pos[len(pos) // 2] if pos else 1.0
        raw = [1.0 / (v if v > 0 else med) for v in vols]
        mr = _mean(raw)
        w = [min(cap, max(floor, r / mr)) for r in raw]
        mw = _mean(w)  # 클리핑 후 재정규화 → 평균명목 고정(총노출 동일)
        return [(x / mw) * CAPITAL_PER_TRADE for x in w]
    raise ValueError(f"unknown scheme: {scheme}")


def sizing_schemes(trades, schemes=("equal", "inverse_vol")):
    """스킴별 포트폴리오 KRW 손익 + tail 지표(worst/p5/std). 동일 총노출에서 분배만 변경.
    음수엣지에서 사이징은 알파가 아닌 risk 재분배 — sum 개선은 '변동성이 손익을 가를 때'만."""
    out = []
    for sc in schemes:
        notion = _notionals(trades, sc)
        krw = [t.net_pct * notion[k] for k, t in enumerate(trades)]
        srt = sorted(krw)
        out.append(
            {
                "scheme": sc,
                "n": len(trades),
                "sum_krw": int(sum(krw)),
                "worst_krw": int(min(krw)) if krw else 0,
                "p5_krw": int(_percentile(srt, 0.05)),
                "std_krw": int(_std(krw)),
            }
        )
    return out


async def load_index_returns(index_code):
    """market_index_daily 에서 index_code 의 일별 종가→close-to-close 수익률 리스트.
    반환: [(date_yyyymmdd, ret)] 오름차순. 데이터 없으면 []."""
    from sqlalchemy import select

    from app.common.database import async_session_factory
    from app.domains.market_index.models import MarketIndexDaily

    async with async_session_factory() as db:
        rows = (
            await db.execute(
                select(MarketIndexDaily.trade_date, MarketIndexDaily.close_price)
                .where(MarketIndexDaily.index_code == index_code)
                .order_by(MarketIndexDaily.trade_date)
            )
        ).all()
    out = []
    prev = None
    for d, c in rows:
        ds = d.strftime("%Y%m%d")
        if prev is not None and prev > 0:
            out.append((ds, (c - prev) / prev))
        prev = c
    return out


def make_prev_ret_lookup(returns):
    """returns=[(date_yyyymmdd, ret)] → prev_ret(kr_date) 함수.
    kr_date(YYYYMMDD)의 '진입 시점에 이미 알려진 직전 지수 수익률' = trade_date < kr_date 중
    가장 최근의 ret. US는 전일 종가(KST 06시 마감)가 국장 개장 전 확정되므로 strict-less 가
    룩어헤드 없는 인과적 신호. 없으면 None."""
    dates = [d for d, _ in returns]
    rets = [r for _, r in returns]

    def prev_ret(kr_date):
        idx = bisect.bisect_left(dates, kr_date) - 1  # 최근 (date < kr_date)
        return rets[idx] if idx >= 0 else None

    return prev_ret


def _net_stats(seg):
    nets = [t.net_pct for t in seg]
    downs = sum(1 for t in seg if t.gap_pct < 0)
    return {
        "n": len(seg),
        "win_pct": sum(1 for x in nets if x > 0) / len(seg) * 100,
        "avg_net": _mean(nets),
        "sum_net_krw": int(sum(x * CAPITAL_PER_TRADE for x in nets)),
        "gap_down_pct": downs / len(seg) * 100,
    }


def _ret_terciles(pairs, labels):
    """pairs=[(trade, signal_ret)] → 신호 수익률 tercile별 net 통계."""
    xs = sorted(pairs, key=lambda p: p[1])
    n = len(xs)
    if n < 6:
        return []
    size = n // 3
    rows = []
    for b in range(3):
        lo = b * size
        hi = n if b == 2 else (b + 1) * size
        seg = xs[lo:hi]
        rows.append(
            {
                "label": labels[b],
                "lo": seg[0][1],
                "hi": seg[-1][1],
                **_net_stats([t for t, _ in seg]),
            }
        )
    return rows


# 음수 th = "하락 US 차단"(전일 US<th 진입 회피), 양수 th = "매우 상승 US일 때만 진입"
# (keep=us_prev>=th). 2026-07-10 확장: 양수 문턱으로 "강한 상승장에서만 거래" 가설 검증.
SKIP_THRESHOLDS = [-0.02, -0.015, -0.01, -0.005, 0.0, 0.003, 0.005, 0.01]


def regime_table(trades, us_prev, kospi_prev):
    """전일 US(SPX)·KR(KOSPI) 수익률 조건부 분석.
    - US prev tercile: 하락US 다음날 진입이 더 나쁜가.
    - skip 임계 스윕: us_prev<th 진입을 차단(keep) vs 차단분(drop)의 net 비교.
    - KOSPI prev tercile: KR 자체 모멘텀과 비교(US가 KR모멘텀 너머 추가 정보인가).
    조건부 분석이라 절대 P&L·유니버스 선택과 무관 — 진입 회피 게이트의 '근거'."""
    rows = [(t, us_prev(t.entry_date), kospi_prev(t.entry_date)) for t in trades]
    with_us = [(t, u) for t, u, _ in rows if u is not None]
    with_kospi = [(t, k) for t, _, k in rows if k is not None]
    out = {
        "n": len(trades),
        "n_with_us": len(with_us),
        "us_terciles": _ret_terciles(with_us, ["저(US하락)", "중", "고(US상승)"]),
        "kospi_terciles": _ret_terciles(with_kospi, ["저(KR하락)", "중", "고(KR상승)"]),
        "base_with_us": _net_stats([t for t, _ in with_us]) if with_us else None,
        "skip": [],
    }
    for th in SKIP_THRESHOLDS:
        keep = [t for t, u in with_us if u >= th]
        drop = [t for t, u in with_us if u < th]
        out["skip"].append(
            {
                "th": th,
                "keep": _net_stats(keep) if keep else None,
                "drop": _net_stats(drop) if drop else None,
            }
        )
    return out


def _parse_args(argv=None) -> argparse.Namespace:
    p = argparse.ArgumentParser(description="일봉 반사실 백테스트")
    p.add_argument("--universe", type=int, default=200)
    p.add_argument("--start", type=str, default=None)
    p.add_argument("--end", type=str, default=None)
    p.add_argument("--strategy", choices=(*STRATEGIES, "all"), default="all")
    p.add_argument("--cost", type=float, default=ROUND_TRIP_COST_PCT)
    p.add_argument("--mode", choices=("mock", "real"), default="real")
    p.add_argument("--optimistic", action="store_true")
    p.add_argument(
        "--sizing",
        action="store_true",
        help="변동성 조건부 tail 진단[V] + 사이징 스킴 비교[S] 출력(사이징 분석용)",
    )
    p.add_argument(
        "--regime",
        action="store_true",
        help="전일 미국장(SPX)·국장(KOSPI) 수익률 조건부 분석[R] 출력(레짐 게이트 검증)",
    )
    return p.parse_args(argv)


_MRV_SWEEP = [0.03, 0.04, 0.05, 0.06, 0.08, None]  # 실현변동성 상한 후보(None=현행)
SWEEP_PARAMS = {
    "pullback": [
        ("high_change_max", [0.14, 0.16, 0.18, 0.25, 1.0]),
        ("high_change_min", [0.05, 0.07, 0.10, 0.12]),
        ("max_realized_vol", _MRV_SWEEP),
    ],
    "closing_price": [
        ("high_change_min", [0.12, 0.15, 0.18, 0.20]),
        ("volume_ratio_max", [0.3, 0.5, 0.7, 1.0]),
        (
            "max_trading_value",
            [100_000_000_000, 200_000_000_000, 400_000_000_000, None],
        ),
        ("max_realized_vol", _MRV_SWEEP),
        ("max_ma_gap", [0.10, 0.15, 0.20, 0.25, 0.30, 0.40, None]),
    ],
    "breakout": [
        ("max_change_rate", [0.15, 0.20, 0.25]),
        ("volume_ratio_min", [1.5, 2.0, 3.0]),
        ("close_vs_high_min", [0.90, 0.93, 0.95]),
        (
            "max_trading_value",
            [100_000_000_000, 200_000_000_000, 400_000_000_000, None],
        ),
        ("max_realized_vol", _MRV_SWEEP),
    ],
}

# ETF 브랜드 prefix (대문자 비교). 종목명이 "<브랜드> ..." 형태면 ETF 로 간주.
ETF_BRAND_PREFIXES = (
    "TIGER",
    "KODEX",
    "SOL",
    "ACE",
    "KBSTAR",
    "RISE",
    "PLUS",
    "HANARO",
    "ARIRANG",
    "KOSEF",
    "KIWOOM",
    "TIMEFOLIO",
    "WON",
    "FOCUS",
    "1Q",
    "BNK",
    "KOACT",
    "UNICORN",
    "TREX",
    "마이다스",
    "마이티",
    "파워",
    "히어로즈",
)


def is_etf_name(name: str) -> bool:
    """종목명 브랜드 prefix 로 ETF 판별 ("KODEX 200" 류). 일반주 오탐 방지 위해
    '브랜드+공백' 또는 브랜드 단독명만 매치."""
    up = (name or "").strip().upper()
    return any(up == b or up.startswith(b + " ") for b in ETF_BRAND_PREFIXES)


SL_SWEEP = [-0.03, -0.04, -0.045, -0.05, -0.06, -0.08]
_CONFIG_NAME = {
    "pullback": "pullback_strategy",
    "closing_price": "closing_price_strategy",
    "breakout": "breakout_strategy",
}


async def load_live_config(strategy):
    """라이브 strategy_config 에서 진입(config.scanner)/청산(exit_rules) 값을 로드.
    실패·부재 시 ENTRY_DEFAULTS/EXIT_DEFAULTS(라이브 미러) 사용."""
    entry = dict(ENTRY_DEFAULTS[strategy])
    exit_cfg = dict(EXIT_DEFAULTS[strategy])
    try:
        from sqlalchemy import select

        from app.common.database import async_session_factory
        from app.domains.setting.models import StrategyConfig
        from app.worker.trading.exit.parser import resolve_exit_config

        async with async_session_factory() as db:
            row = (
                await db.execute(
                    select(StrategyConfig).where(
                        StrategyConfig.name == _CONFIG_NAME[strategy]
                    )
                )
            ).scalar_one_or_none()
        if row and isinstance(row.config, dict):
            scanner = row.config.get("scanner", {})
            for k in list(entry.keys()):
                if k in scanner:
                    entry[k] = scanner[k]
            er = resolve_exit_config(row.config, strategy_type=strategy)
            exit_cfg["sl_pct"] = er.stop_loss.pct
            lv = [(p.pct, p.sell_ratio) for p in er.partial_take_profit.levels]
            if lv:
                if lv[-1][1] != 1.0:
                    lv[-1] = (lv[-1][0], 1.0)
                exit_cfg["levels"] = lv
            else:
                exit_cfg["levels"] = [(er.take_profit.pct, 1.0)]
    except Exception as e:
        print(f"# live config 로드 실패({strategy}), 기본값 사용: {e}", file=sys.stderr)
    return entry, exit_cfg


async def load_universe(limit):
    from app.domains.stock.master_loader import load_stock_master

    master = await load_stock_master()
    kospi = sorted(
        [s for s in master if s["market"] == "kospi"], key=lambda x: x["code"]
    )
    return kospi[:limit]


async def fetch_candles(kis, code, start, end):
    daily = await kis.get_daily_price_range(
        code, start_date=start, end_date=end, period="D"
    )
    rows = [
        DailyCandle(
            date=d.date,
            open=d.open_price,
            high=d.high_price,
            low=d.low_price,
            close=d.close_price,
            volume=d.volume,
        )
        for d in daily
        if d.close_price > 0
    ]
    rows.sort(key=lambda c: c.date)  # 오름차순(과거→최신)
    return rows


async def fetch_all_candles(kis, universe, start, end):
    out = {}
    for item in universe:
        try:
            rows = await fetch_candles(kis, item["code"], start, end)
            if rows:
                out[item["code"]] = rows
        except Exception as e:
            print(f"# fetch 실패 {item['code']}: {e}", file=sys.stderr)
    return out


def format_report(
    strategy,
    entry_cfg,
    exit_cfg,
    baseline,
    sweeps,
    exit_sweep,
    gap,
    optimistic,
    etf_baseline=None,
    etf_trades_excluded=None,
    vol_table=None,
    sizing=None,
    regime=None,
):
    L = []
    mode = "OPTIMISTIC(상한)" if optimistic else "CONSERVATIVE(하한)"
    L.append(f"\n===== {strategy} [{mode}] =====")
    L.append(
        f"[config] SL={exit_cfg['sl_pct']} levels={exit_cfg['levels']} "
        f"entry={ {k: entry_cfg[k] for k in sorted(entry_cfg)} }"
    )
    b = baseline
    L.append(
        f"[베이스라인] N={b['n']} 승률={b['win_pct']:.1f}% "
        f"평균net={b['avg_net'] * 100:+.3f}% 순손익={b['sum_net_krw']:,}원 청산={b['reasons']}"
    )
    if etf_baseline is not None:
        e = etf_baseline
        L.append(
            f"[ETF제외 베이스라인] N={e['n']} 승률={e['win_pct']:.1f}% "
            f"평균net={e['avg_net'] * 100:+.3f}% 순손익={e['sum_net_krw']:,}원 "
            f"(제외된 ETF 트레이드={etf_trades_excluded}건, "
            f"Δ순손익={e['sum_net_krw'] - b['sum_net_krw']:+,}원)"
        )
    for param, rows in sweeps:
        L.append(f"\n[진입 스윕] {param}")
        best = max(
            (r for r in rows if r["n"] >= 20),
            key=lambda r: r["sum_net_krw"],
            default=None,
        )
        for r in rows:
            star = " ★" if best and r["value"] == best["value"] else ""
            vdisp = "무제한(현행)" if r["value"] is None else r["value"]
            L.append(
                f"  {param}={vdisp}: N={r['n']} 승={r['win_pct']:.1f}% "
                f"net평균={r['avg_net'] * 100:+.3f}% 합={r['sum_net_krw']:,}{star}"
            )
    L.append("\n[청산 SL 스윕] (SL 튜닝 효용 검증)")
    for r in exit_sweep:
        L.append(
            f"  sl={r['value']}: N={r['n']} 승={r['win_pct']:.1f}% "
            f"net평균={r['avg_net'] * 100:+.3f}% 합={r['sum_net_krw']:,}"
        )
    L.append(
        f"\n[갭다운 노출] N={gap['n']} 갭다운={gap['gap_down_pct']:.1f}% 버킷={gap['buckets']}"
    )
    if vol_table is not None and vol_table["buckets"]:
        L.append(
            "\n[V] 변동성 조건부 분포 (진입 실현변동성 tercile) — 사이징 다운 정당성 검증"
        )
        L.append("  고변동 분위가 worst↓·std↑·갭다운↑이면 = 변동성 역가중 정당")
        for r in vol_table["buckets"]:
            L.append(
                f"  {r['label']} N={r['n']} vol[{r['vol_lo'] * 100:.2f}~{r['vol_hi'] * 100:.2f}%] "
                f"승={r['win_pct']:.1f}% net평균={r['avg_net'] * 100:+.3f}% "
                f"worst={r['worst_net'] * 100:+.2f}% std={r['std_net'] * 100:.2f}% "
                f"갭다운={r['gap_down_pct']:.1f}%"
            )
    if sizing:
        L.append(
            "\n[S] 사이징 스킴 비교 (동일 총노출, 평균명목 200만 고정 — 분배만 변경)"
        )
        eq = next((s for s in sizing if s["scheme"] == "equal"), None)
        for s in sizing:
            d = ""
            if eq and s["scheme"] != "equal":
                d = (
                    f"  Δsum={s['sum_krw'] - eq['sum_krw']:+,} "
                    f"Δworst={s['worst_krw'] - eq['worst_krw']:+,}(tail) "
                    f"Δstd={s['std_krw'] - eq['std_krw']:+,}"
                )
            L.append(
                f"  {s['scheme']:<12} sum={s['sum_krw']:,}원 worst={s['worst_krw']:,}원 "
                f"p5={s['p5_krw']:,}원 std={s['std_krw']:,}원{d}"
            )
    if regime is not None:
        L.append(
            "\n[R] 레짐 조건부 (전일 US=SPX/KR=KOSPI 종가수익률, 진입일 기준 직전 세션)"
        )
        if not regime.get("us_terciles"):
            L.append(
                f"  US 커버리지 {regime['n_with_us']}/{regime['n']} — 표본 부족 또는 지수데이터 없음(백필 필요)"
            )
        else:
            bw = regime["base_with_us"]
            L.append(
                f"  US 매칭 {regime['n_with_us']}/{regime['n']}건 baseline "
                f"net평균={bw['avg_net'] * 100:+.3f}% 합={bw['sum_net_krw']:,}원"
            )
            L.append("  전일 US(SPX) tercile:")
            for r in regime["us_terciles"]:
                L.append(
                    f"    {r['label']:<9} US[{r['lo'] * 100:+.2f}~{r['hi'] * 100:+.2f}%] "
                    f"N={r['n']} 승={r['win_pct']:.1f}% net평균={r['avg_net'] * 100:+.3f}% "
                    f"합={r['sum_net_krw']:,} 갭다운={r['gap_down_pct']:.1f}%"
                )
            L.append(
                "  skip 임계 스윕 (us_prev<th 진입 차단 → keep=잔존 / drop=차단분):"
            )
            for r in regime["skip"]:
                k, d = r["keep"], r["drop"]
                ks = (
                    f"keep N={k['n']} net평균={k['avg_net'] * 100:+.3f}% 합={k['sum_net_krw']:,}"
                    if k
                    else "keep N=0"
                )
                ds = (
                    f"drop N={d['n']} net평균={d['avg_net'] * 100:+.3f}% 합={d['sum_net_krw']:,}"
                    if d
                    else "drop N=0"
                )
                L.append(f"    th={r['th'] * 100:+.1f}% | {ks} | {ds}")
            if regime["kospi_terciles"]:
                L.append("  [참고] 전일 KOSPI tercile (KR 자체 모멘텀):")
                for r in regime["kospi_terciles"]:
                    L.append(
                        f"    {r['label']:<9} KR[{r['lo'] * 100:+.2f}~{r['hi'] * 100:+.2f}%] "
                        f"N={r['n']} 승={r['win_pct']:.1f}% net평균={r['avg_net'] * 100:+.3f}% "
                        f"합={r['sum_net_krw']:,} 갭다운={r['gap_down_pct']:.1f}%"
                    )
            L.append(
                "  해석: 저(US하락) tercile net이 음수·갭다운↑ 이고 drop net이 크게 음수면 "
                "= 하락 US 다음날 진입 회피가 이득(게이트 후보). US tercile이 평평하면 신호 없음."
            )
    return "\n".join(L)


async def run_strategy(
    strategy,
    candles_by_code,
    cost,
    optimistic,
    etf_codes=None,
    sizing=False,
    us_prev=None,
    kospi_prev=None,
):
    entry_cfg, exit_cfg = await load_live_config(strategy)
    base_trades = run_backtest(
        strategy, candles_by_code, entry_cfg, exit_cfg, cost, optimistic
    )
    baseline = summarize(base_trades)
    sweeps = [
        (
            param,
            sweep_entry(
                strategy,
                candles_by_code,
                entry_cfg,
                exit_cfg,
                param,
                vals,
                cost,
                optimistic,
            ),
        )
        for param, vals in SWEEP_PARAMS[strategy]
    ]
    exit_sweep = sweep_exit(
        strategy,
        candles_by_code,
        entry_cfg,
        exit_cfg,
        "sl_pct",
        SL_SWEEP,
        cost,
        optimistic,
    )
    gap = gap_distribution(base_trades)
    etf_baseline = None
    etf_excluded = None
    if etf_codes is not None:
        etf_baseline = summarize(
            [t for t in base_trades if t.stock_code not in etf_codes]
        )
        etf_excluded = baseline["n"] - etf_baseline["n"]
    vol_table = risk_conditioned_table(base_trades) if sizing else None
    sizing_rows = sizing_schemes(base_trades) if sizing else None
    regime = (
        regime_table(base_trades, us_prev, kospi_prev)
        if (us_prev is not None and kospi_prev is not None)
        else None
    )
    return format_report(
        strategy,
        entry_cfg,
        exit_cfg,
        baseline,
        sweeps,
        exit_sweep,
        gap,
        optimistic,
        etf_baseline=etf_baseline,
        etf_trades_excluded=etf_excluded,
        vol_table=vol_table,
        sizing=sizing_rows,
        regime=regime,
    )


async def main():
    import logging

    import app.bootstrap  # noqa: F401
    import structlog

    # app.bootstrap 의 structlog 은 레벨 필터가 없어 KIS DEBUG 로그가 stdout(리포트)에 섞인다.
    # 리포트만 깨끗이 출력하도록 WARNING 미만을 드롭(기존 processors/logger_factory 유지).
    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING)
    )

    from redis.asyncio import from_url

    from app.external.kis.auth import KisAuth
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    args = _parse_args()
    end = args.end or datetime.now().strftime("%Y%m%d")
    start = args.start or (
        datetime.strptime(end, "%Y%m%d") - timedelta(days=730)
    ).strftime("%Y%m%d")
    strategies = STRATEGIES if args.strategy == "all" else (args.strategy,)

    redis_client = from_url(
        os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0"), decode_responses=True
    )
    kis = KisDomesticStock(
        KisRestClient(KisAuth(redis_client=redis_client, mode=args.mode))
    )

    universe = await load_universe(args.universe)
    print(
        f"# 유니버스={len(universe)} 기간={start}~{end} 비용={args.cost} optimistic={args.optimistic}"
    )

    # ETF 차원 진단: 마스터 전체 vs 선정 universe 의 ETF 브랜드 매치 현황.
    from app.domains.stock.master_loader import load_stock_master

    master = await load_stock_master()
    master_etfs = [s for s in master if is_etf_name(s["name"])]
    uni_etfs = [s for s in universe if is_etf_name(s["name"])]
    etf_codes = {s["code"] for s in uni_etfs}
    print(
        f"# ETF 브랜드 매치: 마스터 전체={len(master_etfs)}개 / "
        f"universe 상위{len(universe)}(코드순)={len(uni_etfs)}개 "
        f"{[(s['code'], s['name']) for s in uni_etfs][:10]}"
    )

    candles_by_code = await fetch_all_candles(kis, universe, start, end)
    print(f"# 캔들 확보 종목={len(candles_by_code)}")

    us_prev = kospi_prev = None
    if args.regime:
        us_ret = await load_index_returns("SPX")
        kospi_ret = await load_index_returns("KOSPI")
        us_prev = make_prev_ret_lookup(us_ret)
        kospi_prev = make_prev_ret_lookup(kospi_ret)
        print(f"# 레짐 지수 로드: SPX={len(us_ret)}일 KOSPI={len(kospi_ret)}일")

    for st in strategies:
        print(
            await run_strategy(
                st,
                candles_by_code,
                args.cost,
                args.optimistic,
                etf_codes=etf_codes,
                sizing=args.sizing,
                us_prev=us_prev,
                kospi_prev=kospi_prev,
            )
        )

    print(
        "\n# 한계: 청산=익일 단일바 근사(갭 정확/장중 SL우선 보수/타임아웃=시가). "
        "절대 P&L 하한, 상대 비교 유효. 유니버스=마스터 상위N(과거 rank 부재). "
        "동일 데이터 임계값 탐색 → 과적합, forward 확인 전 운영 금지."
    )


if __name__ == "__main__":
    asyncio.run(main())
