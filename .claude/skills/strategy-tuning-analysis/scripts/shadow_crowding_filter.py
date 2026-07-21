"""크라우딩/급등(복권형) 배제 필터 반사실 백테스트 (신규 후보 검증 — docs/strategy-research.md).

가설(2026-07-21 외부 리서치): 개인 쏠림·복권형(최근 급등/거래대금 폭증) 종목은 이후
수익률이 나쁘다(MAX effect·retail attention 역행). 우리 일봉 전략(breakout·pullback,
참조로 closing_price) 진입에 "쏠림 프록시" 배제 필터를 얹으면 손실 트리밍이 되는지
counterfactual_daily.py(cfd)의 진입 재구성·익일 청산 모델 위에서 검증한다.

프록시(전부 일봉 가격/거래대금, 진입일 종가 시점 인과):
  max20_prior  직전 20봉(진입일 제외) 최대 일간수익률 — MAX/복권형
  runup20      20봉 누적 상승률(진입일 포함) — 급등 추격 정도
  tv_ratio     진입일 거래대금 / 직전 20봉 평균 — 거래대금 스파이크(관심 쏠림)
  updays10     최근 10봉 중 종가상승 일수 — 과열 지속
  vol20        진입 직전 실현변동성(cfd Trade.vol) — 기존 게이트와 중복 확인용 대조군

한계: ①진짜 개인 수급(RTP·개인 순매수)은 서버 IP에서 KRX data API 차단(LOGOUT)·KIS
이력 API 부재로 **미검증(instrumentation gap)** — 이 스크립트는 가격/거래대금 근사만.
②in-sample 임계 탐색 → forward 확인 전 운영 금지. ③유니버스=마스터 상위N 자기선택.
④내부 반증 이력과 교차해석 필수: closing_price 이격도 반증(06-22)·breakout 과열
tercile 비단조(07-10) — 프록시 tercile이 비단조면 같은 결론(필터 무효)로 판정.

실행: docker cp counterfactual_daily.py auto-stock-api:/app/cfd.py
      docker cp shadow_crowding_filter.py auto-stock-api:/app/scf.py
      docker exec -w /app auto-stock-api python scf.py --universe 200
"""

from __future__ import annotations

import argparse
import asyncio
import math
import os
import sys
from datetime import datetime, timedelta

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

import cfd  # counterfactual_daily.py (같은 디렉토리에 cfd.py 로 복사)

STRATEGIES = ("breakout", "pullback", "closing_price")
PROXIES = ("max20_prior", "runup20", "tv_ratio", "updays10", "vol20")
QUANTILES = (0.5, 0.7, 0.8, 0.9)


def _tv(c):
    return c.close * c.volume


def compute_proxies(trade, candles, idx_of):
    i = idx_of.get(trade.entry_date)
    if i is None or i < 21:
        return None
    closes = [c.close for c in candles]
    rets = [
        (closes[j] - closes[j - 1]) / closes[j - 1]
        for j in range(i - 20, i)
        if closes[j - 1] > 0
    ]
    tvs = [_tv(candles[j]) for j in range(i - 20, i)]
    mean_tv = sum(tvs) / len(tvs) if tvs else 0
    return {
        "max20_prior": max(rets) if rets else 0.0,
        "runup20": closes[i] / closes[i - 20] - 1 if closes[i - 20] > 0 else 0.0,
        "tv_ratio": _tv(candles[i]) / mean_tv if mean_tv > 0 else 0.0,
        "updays10": sum(1 for j in range(i - 9, i + 1) if closes[j] > closes[j - 1]),
        "vol20": trade.vol,
    }


def pearson(xs, ys):
    n = len(xs)
    if n < 3:
        return float("nan")
    mx, my = sum(xs) / n, sum(ys) / n
    cov = sum((x - mx) * (y - my) for x, y in zip(xs, ys))
    sx = math.sqrt(sum((x - mx) ** 2 for x in xs))
    sy = math.sqrt(sum((y - my) ** 2 for y in ys))
    return cov / (sx * sy) if sx > 0 and sy > 0 else float("nan")


def _quantile(sorted_xs, q):
    idx = min(int(len(sorted_xs) * q), len(sorted_xs) - 1)
    return sorted_xs[idx]


def fmt_stats(s):
    if not s:
        return "n=0"
    return (
        f"n={s['n']:>3} 승{s['win_pct']:>5.1f}% avg{s['avg_net'] * 100:>+7.3f}% "
        f"sum{s['sum_net_krw']:>+11,} 갭다운{s['gap_down_pct']:>4.0f}%"
    )


def report_strategy(strategy, trades, candles_by_code):
    idx_maps = {
        code: {c.date: i for i, c in enumerate(cs)}
        for code, cs in candles_by_code.items()
    }
    rows = []
    for t in trades:
        px = compute_proxies(t, candles_by_code[t.stock_code], idx_maps[t.stock_code])
        if px:
            rows.append((t, px))
    base = cfd._net_stats([t for t, _ in rows]) if rows else None
    print(f"\n===== [{strategy}] 프록시 산출 N={len(rows)}/{len(trades)} =====")
    if not rows:
        return
    print(f"baseline: {fmt_stats(base)}")

    nets = [t.net_pct for t, _ in rows]
    vols = [px["vol20"] for _, px in rows]
    print(
        "\n[상관] corr(프록시, net) / corr(프록시, vol20) — vol20과 중복이면 기존 게이트 재측정"
    )
    for p in PROXIES:
        vals = [px[p] for _, px in rows]
        print(
            f"  {p:<12} r_net={pearson(vals, nets):>+6.3f}  r_vol={pearson(vals, vols):>+6.3f}"
        )

    for p in PROXIES:
        pairs = [(t, px[p]) for t, px in rows]
        terc = cfd._ret_terciles(pairs, ["저", "중", "고"])
        print(f"\n[tercile] {p} (단조 하락이어야 '고=쏠림 배제' 근거)")
        for r in terc:
            print(f"  {r['label']} [{r['lo']:+.3f}~{r['hi']:+.3f}] {fmt_stats(r)}")
        svals = sorted(v for _, v in pairs)
        print(f"[임계 스윕] {p} > q 배제 (keep vs drop)")
        for q in QUANTILES:
            th = _quantile(svals, q)
            keep = [t for t, v in pairs if v <= th]
            drop = [t for t, v in pairs if v > th]
            print(
                f"  q{int(q * 100)}={th:+.3f}: keep {fmt_stats(cfd._net_stats(keep) if keep else None)}"
                f" | drop {fmt_stats(cfd._net_stats(drop) if drop else None)}"
            )


async def main():
    import logging

    import app.bootstrap  # noqa: F401
    import structlog

    structlog.configure(
        wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING)
    )
    p = argparse.ArgumentParser()
    p.add_argument("--universe", type=int, default=200)
    p.add_argument("--cost", type=float, default=cfd.ROUND_TRIP_COST_PCT)
    p.add_argument("--mode", default="real")
    p.add_argument("--start", default=None)
    p.add_argument("--end", default=None)
    args = p.parse_args()
    end = args.end or datetime.now().strftime("%Y%m%d")
    start = args.start or (
        datetime.strptime(end, "%Y%m%d") - timedelta(days=730)
    ).strftime("%Y%m%d")

    from redis.asyncio import from_url

    from app.external.kis.auth import KisAuth
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    redis_client = from_url(
        os.getenv("REDIS_URL", "redis://auto-stock-redis:6379/0"), decode_responses=True
    )
    kis = KisDomesticStock(
        KisRestClient(KisAuth(redis_client=redis_client, mode=args.mode))
    )
    universe = await cfd.load_universe(args.universe)
    print(
        f"# 크라우딩 필터 백테스트 유니버스={len(universe)} 기간={start}~{end} 비용={args.cost}"
    )
    candles_by_code = await cfd.fetch_all_candles(kis, universe, start, end)
    print(f"# 캔들 확보 종목={len(candles_by_code)}")

    for st in STRATEGIES:
        entry_cfg, exit_cfg = await cfd.load_live_config(st)
        trades = cfd.run_backtest(
            st, candles_by_code, entry_cfg, exit_cfg, args.cost, False
        )
        report_strategy(st, trades, candles_by_code)

    print(
        "\n# 해석 가이드: tercile 단조 하락 + drop 코호트 avg_net<0 + r_vol 낮음(기존 vol"
        " 게이트와 비중복)이어야 신규 필터 근거. 개인 수급 원데이터는 미검증(적재 인프라 필요)."
        " in-sample — forward 확인 전 운영 금지."
    )


if __name__ == "__main__":
    asyncio.run(main())
