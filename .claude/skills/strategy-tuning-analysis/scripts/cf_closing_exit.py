"""closing_price/breakout 청산 horizon 반사실 — "09:30 시간만료에 던지지 말고 더 들었으면?"

counterfactual_daily.py 의 진입 로직(라이브 config 미러)을 재사용하되, 청산을 익일 단일바
timeout(시가≈09:30) 하나가 아니라 여러 horizon 으로 비교한다. 동일 진입·동일 손절(-5%)을
깔고 청산 시점만 바꿔, '수익을 끊는 게 09:30 시간캡인가 / +5% 익절캡인가 / 더 들면 갭위험만
키우나'를 분리한다.

auto-stock-api 컨테이너에서 실행:
    docker cp counterfactual_daily.py auto-stock-api:/app/cfd.py
    docker cp cf_closing_exit.py auto-stock-api:/app/cfx.py
    docker exec -w /app auto-stock-api python cfx.py --universe 200 --strategy closing_price

청산 정책(모두 net=gross-cost, 진입=전일 종가):
  현행0930      : TP+5/SL-5, 시간캡 09:30≈익일시가  (라이브 근사 = 베이스라인)
  →T1종가       : TP+5/SL-5 유지, 시간캡만 09:30→T1 종가로 연장
  T1종가_노캡   : SL-5만, +5% 익절캡 제거(상방 개방), T1 종가 청산
  T1고가_상한   : SL-5, T1 고가 청산(낙관 상한 — 도달 불가, 천장 참고용)
  T2/T3/T5종가  : SL-5만, N일 보유 후 종가 청산(매일 손절 체크 = 멀티데이 갭위험 노출)
  trail2/trail3 : SL-5, 진입 후 일봉 고가 peak 대비 2%/3% 되밀리면 청산(최대 5일)

한계: counterfactual_daily 와 동일(익일 단일바 근사). 추가로 ①+5% TP 는 라이브가 09:00~09:30
틱 체크인데 여기선 당일 고가 도달로 근사(TP 과대). ②장중 SL/TP 동시 도달 시 SL 우선(보수).
③멀티데이·트레일은 일봉 고저로만 — 장중 경로 무시(보수). ④동일데이터 정책탐색=과적합,
forward 검증 전 운영 금지. 상대 비교용.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

import cfd  # counterfactual_daily.py (컨테이너에 cfd.py 로 복사)
from cfd import (
    CAPITAL_PER_TRADE,
    ROUND_TRIP_COST_PCT,
    ENTRY_FUNCS,
    _min_history,
    fetch_all_candles,
    load_live_config,
    load_universe,
    realized_vol,
)

TP_PCT = (
    0.05  # closing_price 단일 익절선(라이브). breakout 은 levels 라 별도(아래서 덮음)
)


def _ret(px, e):
    return (px - e) / e if e > 0 else 0.0


def sim_policies(entry, path, sl_pct, tp_pct):
    """entry=전일 종가, path=익일부터 candles(오름차순, 최대 5개 사용).
    각 정책의 gross_pct 반환(미산출 정책은 None)."""
    e = entry
    t1 = path[0]
    o1, h1, l1, c1 = t1.open, t1.high, t1.low, t1.close

    def stop_on_day(d):
        """그날 손절/갭 처리. 반환 (exited, gross). gap<=SL → 시가, 장중 low<=SL → SL."""
        if _ret(d.open, e) <= sl_pct:
            return True, _ret(d.open, e)  # 갭다운 손절(시가)
        if _ret(d.low, e) <= sl_pct:
            return True, sl_pct
        return False, 0.0

    out = {}

    # ── TP+5 유지 정책 2종: 현행0930 vs →T1종가 ────────────────────
    # 갭 우선 → 장중 TP/SL(SL 우선 보수) → 미도달 시 시간캡
    def tp_sl_then(timecap_px):
        if _ret(o1, e) <= sl_pct:
            return _ret(o1, e)  # 갭 손절
        if _ret(o1, e) >= tp_pct:
            return _ret(o1, e)  # 갭 익절(시가가 이미 TP 초과)
        if _ret(l1, e) <= sl_pct:
            return sl_pct  # 장중 손절(보수: SL 우선)
        if _ret(h1, e) >= tp_pct:
            return tp_pct  # 장중 익절(+5% 캡)
        return _ret(timecap_px, e)  # 미도달 → 시간캡 가격

    out["현행0930"] = tp_sl_then(o1)  # 시간캡=09:30≈시가
    out["→T1종가"] = tp_sl_then(c1)  # 시간캡=T1 종가

    # ── 익절캡 제거(SL-5만) horizon 청산 ──────────────────────────
    # T1 종가(노캡): 갭/장중 SL 만, 아니면 T1 종가
    ex, g = stop_on_day(t1)
    out["T1종가_노캡"] = g if ex else _ret(c1, e)
    # T1 고가 상한(천장 참고): 갭손절 아니면 T1 고가
    out["T1고가_상한"] = _ret(o1, e) if _ret(o1, e) <= sl_pct else _ret(h1, e)

    # T2/T3/T5 종가: 매일 SL 체크, 미도달이면 마지막날 종가
    for H in (2, 3, 5):
        if len(path) < H:
            out[f"T{H}종가"] = None
            continue
        res = None
        for d in path[:H]:
            ex, g = stop_on_day(d)
            if ex:
                res = g
                break
        out[f"T{H}종가"] = res if res is not None else _ret(path[H - 1].close, e)

    # 트레일링(일봉 고가 peak 대비 되밀림): 최대 5일
    for trail, key in ((0.02, "trail2%"), (0.03, "trail3%")):
        if len(path) < 1:
            out[key] = None
            continue
        peak = e
        res = None
        for d in path[:5]:
            ex, g = stop_on_day(d)
            if ex:
                res = g
                break
            peak = max(peak, d.high)
            # 그날 종가가 peak 대비 trail 이상 되밀렸으면 종가 청산
            if peak > 0 and (peak - d.close) / peak >= trail:
                res = _ret(d.close, e)
                break
        out[key] = res if res is not None else _ret(path[-1].close, e)

    return out


POLICIES = [
    "현행0930",
    "→T1종가",
    "T1종가_노캡",
    "T1고가_상한",
    "T2종가",
    "T3종가",
    "T5종가",
    "trail2%",
    "trail3%",
]


def run(strategy, candles_by_code, entry_cfg, sl_pct, tp_pct, cost):
    entry_fn = ENTRY_FUNCS[strategy]
    need = _min_history(strategy, entry_cfg)
    # policy -> list of net_pct
    acc = {p: [] for p in POLICIES}
    n_entries = 0
    for code, candles in candles_by_code.items():
        if len(candles) < need + 2:
            continue
        for i in range(need, len(candles) - 1):
            ok, _ = entry_fn(candles, i, entry_cfg)
            if not ok:
                continue
            entry = candles[i].close
            if entry <= 0:
                continue
            path = candles[i + 1 : i + 6]  # T+1..T+5
            if not path:
                continue
            n_entries += 1
            pol = sim_policies(entry, path, sl_pct, tp_pct)
            for p in POLICIES:
                g = pol.get(p)
                if g is not None:
                    acc[p].append(g - cost)
    return n_entries, acc


def summ(nets):
    n = len(nets)
    if n == 0:
        return (0, 0.0, 0.0, 0, 0.0)
    wins = sum(1 for x in nets if x > 0)
    avg = sum(nets) / n
    worst = min(nets)
    return (n, wins / n * 100, avg * 100, int(avg * CAPITAL_PER_TRADE * n), worst * 100)


def report(strategy, n_entries, acc, sl_pct, tp_pct, cost):
    L = [
        f"\n===== {strategy} 청산 horizon 비교 (진입 N={n_entries}, SL={sl_pct}, TP캡={tp_pct}, 비용={cost}) ====="
    ]
    L.append(
        f"{'정책':<12}{'N':>6}{'승률%':>8}{'평균net%':>10}{'합계net원':>14}{'worst%':>9}  Δ합계(vs현행)"
    )
    base_sum = None
    for p in POLICIES:
        n, win, avg, ssum, worst = summ(acc[p])
        if p == "현행0930":
            base_sum = ssum
        d = "" if base_sum is None else f"{ssum - base_sum:+,}"
        L.append(f"{p:<12}{n:>6}{win:>8.1f}{avg:>10.3f}{ssum:>14,}{worst:>9.2f}  {d}")
    return "\n".join(L)


async def main():
    import logging

    import app.bootstrap  # noqa: F401
    import structlog

    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING)
    )

    from redis.asyncio import from_url

    from app.external.kis.auth import KisAuth
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    p = argparse.ArgumentParser()
    p.add_argument("--universe", type=int, default=200)
    p.add_argument(
        "--strategy",
        choices=("closing_price", "breakout", "all"),
        default="closing_price",
    )
    p.add_argument("--mode", choices=("mock", "real"), default="real")
    p.add_argument("--cost", type=float, default=ROUND_TRIP_COST_PCT)
    p.add_argument("--start", type=str, default=None)
    p.add_argument("--end", type=str, default=None)
    args = p.parse_args()

    from datetime import datetime, timedelta

    end = args.end or datetime.now().strftime("%Y%m%d")
    start = args.start or (
        datetime.strptime(end, "%Y%m%d") - timedelta(days=730)
    ).strftime("%Y%m%d")
    strategies = (
        ("closing_price", "breakout") if args.strategy == "all" else (args.strategy,)
    )

    redis_client = from_url(
        os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0"), decode_responses=True
    )
    kis = KisDomesticStock(
        KisRestClient(KisAuth(redis_client=redis_client, mode=args.mode))
    )

    universe = await load_universe(args.universe)
    print(
        f"# 유니버스={len(universe)} 기간={start}~{end} 비용={args.cost} mode={args.mode}"
    )
    candles_by_code = await fetch_all_candles(kis, universe, start, end)
    print(f"# 캔들 확보 종목={len(candles_by_code)}")

    for st in strategies:
        entry_cfg, exit_cfg = await load_live_config(st)
        sl_pct = exit_cfg["sl_pct"]
        # TP캡: closing 은 단일 익절선, breakout 은 첫 분할레벨을 +5% 근사로 사용
        tp_pct = exit_cfg["levels"][0][0] if exit_cfg.get("levels") else TP_PCT
        n_entries, acc = run(st, candles_by_code, entry_cfg, sl_pct, tp_pct, args.cost)
        print(report(st, n_entries, acc, sl_pct, tp_pct, args.cost))

    print(
        "\n# 한계: 익일단일바 근사(갭 정확/장중 SL우선/TP는 당일고가 근사로 과대). "
        "멀티데이·트레일은 일봉 고저만(장중경로 무시·보수). 상한=T1고가는 도달불가 천장. "
        "동일데이터 정책탐색=과적합, forward 검증 전 운영 금지."
    )


if __name__ == "__main__":
    asyncio.run(main())
