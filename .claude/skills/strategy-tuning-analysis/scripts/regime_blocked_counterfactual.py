"""레짐 게이트로 미매수된 실제 후보의 "게이트 통과 시" 반사실 손익.

레짐 게이트(2026-06-26 활성)가 진입을 막은 실제 대표후보(disclosure.is_representative=True
AND entered_at IS NULL, pullback/breakout)를 뽑아, 만약 그날 매수됐다면(종가 매수 →
익일 청산룰) 손익이 어땠을지 KIS 일봉으로 재생한다. counterfactual_daily 의 청산 모델을
그대로 재사용(익일 단일 바: 갭 정확·장중 SL우선 보수·optimistic=고가 분할TP 인정).

대조군으로 같은 기간 '진입된' 대표후보도 함께 계산해, 게이트가 실제로 손실을 피했는지
(=blocked 평균이 entered 평균보다 나쁜지) 비교한다.

실행(auto-stock-api 컨테이너):
    docker cp regime_blocked_counterfactual.py auto-stock-api:/app/rbc.py
    docker cp counterfactual_daily.py auto-stock-api:/app/cfd.py
    docker exec -w /app auto-stock-api python rbc.py
"""

from __future__ import annotations

import asyncio
import sys
from datetime import datetime, timedelta

if "/app" not in sys.path:
    sys.path.insert(0, "/app")

import cfd  # counterfactual_daily.py

SINCE = "20260626"  # 레짐 게이트 활성일


async def load_candidates(db):
    """대표후보(pullback/breakout, SINCE 이후) → [(strat, code, rcept_dt, entered)]."""
    from sqlalchemy import text

    rows = (
        await db.execute(
            text(
                """
                SELECT split_part(rcept_no,'_',1) AS strat, stock_code, rcept_dt,
                       (entered_at IS NOT NULL) AS entered
                FROM disclosure
                WHERE is_representative = true
                  AND (rcept_no LIKE 'pullback%' OR rcept_no LIKE 'breakout%')
                  AND rcept_dt >= :since
                ORDER BY rcept_dt
                """
            ),
            {"since": SINCE},
        )
    ).all()
    return [(r[0], r[1], r[2], r[3]) for r in rows]


async def prior_spx(db, rcept_dt):
    from sqlalchemy import text

    row = (
        await db.execute(
            text(
                """
                WITH s AS (
                  SELECT trade_date,
                         close_price/LAG(close_price) OVER (ORDER BY trade_date)-1 AS ret
                  FROM market_index_daily WHERE index_code='SPX')
                SELECT ret FROM s
                WHERE trade_date < to_date(:d,'YYYYMMDD')
                ORDER BY trade_date DESC LIMIT 1
                """
            ),
            {"d": rcept_dt},
        )
    ).scalar_one_or_none()
    return float(row) if row is not None else None


def _fmt(x, d=3):
    return "n/a" if x is None else f"{x * 100:+.{d}f}%"


async def main():
    import logging

    import app.bootstrap  # noqa: F401
    import structlog

    structlog.configure(wrapper_class=structlog.make_filtering_bound_logger(logging.WARNING))

    from redis.asyncio import from_url

    from app.common.database import async_session_factory
    from app.external.kis.auth import KisAuth
    from app.external.kis.domestic_stock import KisDomesticStock
    from app.external.kis.rest_client import KisRestClient

    redis_client = from_url("redis://auto-stock-redis:6379/0", decode_responses=True)
    kis = KisDomesticStock(KisRestClient(KisAuth(redis_client=redis_client, mode="real")))

    async with async_session_factory() as db:
        cands = await load_candidates(db)
        # 전략별 라이브 청산 config 로드
        exit_cfg = {}
        for strat in {c[0] for c in cands}:
            _, ec = await cfd.load_live_config(strat)
            exit_cfg[strat] = ec

        print(f"# 레짐 게이트({SINCE}~) 대표후보 반사실 — 비용 {cfd.ROUND_TRIP_COST_PCT:.2%}")
        print(f"# 후보 {len(cands)}건 (blocked=미매수 / entered=대조군)")
        print(
            f"\n{'날짜':<9}{'전략':<9}{'종목':<8}{'상태':<8}{'전일SPX':<9}"
            f"{'진입가':>8}{'익일청산':>10}{'net(보수)':>10}{'net(낙관)':>10}"
        )

        agg = {}  # (status) -> list of (net_cons, net_opt)
        for strat, code, rcept_dt, entered in cands:
            spx = await prior_spx(db, rcept_dt)
            start = (datetime.strptime(rcept_dt, "%Y%m%d") - timedelta(days=40)).strftime("%Y%m%d")
            end = (datetime.strptime(rcept_dt, "%Y%m%d") + timedelta(days=15)).strftime("%Y%m%d")
            try:
                bars = await cfd.fetch_candles(kis, code, start, end)
            except Exception as e:
                print(f"{rcept_dt:<9}{strat:<9}{code:<8} fetch 실패: {e}")
                continue
            idx = next((i for i, b in enumerate(bars) if b.date == rcept_dt), None)
            status = "entered" if entered else "blocked"
            if idx is None or idx + 1 >= len(bars):
                print(
                    f"{rcept_dt:<9}{strat:<9}{code:<8}{status:<8}{_fmt(spx):<9}{'(익일 데이터 없음 — 청산 미완료)':>40}"
                )
                continue
            entry = bars[idx].close
            nb = bars[idx + 1]
            ec = exit_cfg[strat]
            _, gross_c = cfd.simulate_overnight_exit(entry, nb, ec["sl_pct"], ec["levels"], optimistic=False)
            reason, gross_o = cfd.simulate_overnight_exit(entry, nb, ec["sl_pct"], ec["levels"], optimistic=True)
            net_c = gross_c - cfd.ROUND_TRIP_COST_PCT
            net_o = gross_o - cfd.ROUND_TRIP_COST_PCT
            agg.setdefault(status, []).append((net_c, net_o))
            print(
                f"{rcept_dt:<9}{strat:<9}{code:<8}{status:<8}{_fmt(spx):<9}"
                f"{entry:>8}{nb.date[4:]:>10}{_fmt(net_c):>10}{_fmt(net_o):>10}"
            )

        print("\n# 집계 (net 평균 / 합)")
        for status in ("blocked", "entered"):
            rows = agg.get(status, [])
            if not rows:
                print(f"  {status}: 완료 표본 0")
                continue
            n = len(rows)
            mc = sum(r[0] for r in rows) / n
            mo = sum(r[1] for r in rows) / n
            sc = sum(r[0] for r in rows)
            so = sum(r[1] for r in rows)
            print(f"  {status}: N={n} | net 보수 평균 {_fmt(mc)} 합 {_fmt(sc)} | 낙관 평균 {_fmt(mo)} 합 {_fmt(so)}")
        print(
            "\n# 해석: blocked 평균이 음수/entered보다 나쁘면 게이트가 손실을 피한 것(규율 작동). "
            "양수면 게이트가 수익 기회를 놓친 것. 익일 단일바 근사·소표본·in-sample 유의."
        )


if __name__ == "__main__":
    asyncio.run(main())
