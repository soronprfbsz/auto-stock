"""신규 스캘핑 전략 백테스트 — "오전 눌림목 바운스" 후보 검증.

scan_detail scalping 행 중 **풀 틱 피처(context object) + forward price** 보유분
(주로 signal_shadow near-miss 캡처)에 청산룰을 재생해 가상 실현 손익을 라벨링하고,
여러 진입 필터(전략)별 net ROI 를 비교한다.

counterfactual_scalping.py 와 차이:
    - phase 를 signal/entry 에 한정하지 않고 signal_shadow 까지 포함(피처 분산 확보)
    - 파생 지표(vwap 이격·임펄스비·체결강도 모멘텀) 계산
    - 진입 필터 = 다중 피처 조합 전략으로 일반화, 청산룰 파라미터화
    - 왕복비용 차감 net 손익으로 평가(25bp 현실·30bp 보수)

auto-stock-api 컨테이너 안에서 실행:
    docker cp scalping_morning_pullback_backtest.py auto-stock-api:/app/
    docker exec -w /app auto-stock-api python scalping_morning_pullback_backtest.py

옵션: --days N (최근 N일), --cost 0.0025 (왕복비용)

한계:
    - 라벨 모집단 = 틱피처+forward 보유 행만(현재 ~340). signal_shadow 캡처 도입(2026-05-22)
      이후 누적분이라 표본이 얇고 최근에 쏠림 → 결과는 후보 발굴용, 운영 전 forward 검증 필수.
    - intrabar 3-포인트(60/120/180s) 근사 → 절대 P&L 근사, 전략 간 상대비교 유효.
    - P&L 은 forward price(실제 시장가) 기반이라 trading_mode(mock/real) 무관 → 풀링.
"""

from __future__ import annotations

import statistics

POINTS = (60, 120, 180)


def simulate_exit(
    p0,
    fwd,
    timeout_sec,
    tp_pct,
    sl_pct,
    be_plus_sec=90.0,
    be_plus_pct=0.008,
    points=POINTS,
):
    """forward path에 청산룰 재생 → {pnl, reason, sec}."""
    last_pct, last_sec = 0.0, 0
    for sec in points:
        price = fwd.get(sec)
        if price is None or price <= 0 or p0 <= 0:
            continue
        pct = (price - p0) / p0
        last_pct, last_sec = pct, sec
        if pct <= sl_pct:
            return {"pnl": sl_pct, "reason": "SL", "sec": sec}
        if pct >= tp_pct:
            return {"pnl": tp_pct, "reason": "TP", "sec": sec}
        if sec >= be_plus_sec and pct >= be_plus_pct:
            return {"pnl": pct, "reason": "BE+", "sec": sec}
        if sec >= timeout_sec:
            return {"pnl": pct, "reason": "TO", "sec": sec}
    return {"pnl": last_pct, "reason": "TO", "sec": last_sec}


def derive(ctx, p0):
    """파생 지표 계산."""
    d = dict(ctx)
    vd, v60 = ctx.get("vwap_day"), ctx.get("vwap_60s")
    d["vwap_day_gap"] = (p0 - vd) / vd * 100 if vd else None
    d["vwap_60s_gap"] = (p0 - v60) / v60 * 100 if v60 else None
    trn, trb = ctx.get("tick_rate_now"), ctx.get("tick_rate_baseline")
    d["impulse_ratio"] = (trn / trb) if (trn and trb and trb > 0) else None
    return d


# ── 전략 정의 (진입 필터: rec -> bool) ──────────────────────
def S1(r):  # 오전 눌림목 바운스 (정제 승자)
    return (
        r["hour"] <= 10
        and r.get("change_pct", 99) <= 12
        and r.get("range_position", 9) <= 0.25
    )


def S2(r):  # VWAP 지지 저변동
    return (
        r.get("vwap_day_gap") is not None
        and r["vwap_day_gap"] <= 0.2
        and r.get("range_width_pct", 9) <= 0.5
        and r.get("change_pct", 99) <= 12
        and r.get("range_position", 9) <= 0.4
    )


def S3(r):  # 적정 매수우위 바닥 (극단 imbalance 배제)
    return (
        r.get("imbalance_ratio") is not None
        and 1.3 <= r["imbalance_ratio"] <= 2.5
        and r.get("range_position", 9) <= 0.35
    )


# 청산: 승자 포켓 재최적화 결과
EXIT_WINNER = (
    120,
    0.020,
    -0.003,
)  # timeout 120s / TP +2.0% / SL -0.3% / be_plus +0.8%@90s


def evaluate(rows, ent, exit_params, cost):
    to, tp, sl = exit_params
    kept = [r for r in rows if ent(r)]
    sims = [simulate_exit(r["p0"], r["fwd"], to, tp, sl) for r in kept]
    n = len(sims)
    if n == 0:
        return None
    g = [s["pnl"] for s in sims]
    gm = statistics.mean(g) * 100
    win = sum(1 for x in g if x > 0) / n * 100
    return {
        "n": n,
        "win": win,
        "gross_mean": gm,
        "gross_sum": sum(g) * 100,
        "net_mean": gm - cost * 100,
        "net_sum": (gm - cost * 100) * n,
        "reasons": {
            x: sum(1 for s in sims if s["reason"] == x)
            for x in set(s["reason"] for s in sims)
        },
    }


async def load(db, days=None):
    from datetime import datetime, timedelta, timezone

    from sqlalchemy import func, select

    from app.common.market.timezone import KST
    from app.domains.scan_detail.models import ScanDetail

    where = [
        ScanDetail.strategy_type == "scalping",
        func.json_typeof(ScanDetail.context) == "object",
        ScanDetail.price_at_event.isnot(None),
        (
            ScanDetail.price_after_1m.isnot(None)
            | ScanDetail.price_after_2m.isnot(None)
            | ScanDetail.price_after_3m.isnot(None)
        ),
    ]
    if days is not None:
        where.append(
            ScanDetail.created_at >= datetime.now(timezone.utc) - timedelta(days=days)
        )
    q = select(ScanDetail).where(*where)
    rows = []
    for row in (await db.execute(q)).scalars().all():
        ctx = row.context
        if not isinstance(ctx, dict) or "range_position" not in ctx:
            continue
        p0 = row.price_at_event
        if not p0 or p0 <= 0:
            continue
        ts_kst = row.created_at.astimezone(KST)
        rec = derive(ctx, p0)
        rec["p0"] = p0
        rec["fwd"] = {
            60: row.price_after_1m,
            120: row.price_after_2m,
            180: row.price_after_3m,
        }
        rec["hour"] = ts_kst.hour
        rec["date"] = ts_kst.strftime("%Y-%m-%d")
        rec["phase"] = row.phase
        rows.append(rec)
    return rows


def report(rows, cost):
    print("# 신규 스캘핑 백테스트 — 오전 눌림목 바운스 후보")
    print(
        f"라벨 모집단: {len(rows)}행  |  왕복비용 {cost * 100:.2f}%  |  청산 TO120/TP2.0/SL-0.3\n"
    )
    print("===== 3개 전략 비교 =====")
    for name, fn in [
        ("S1 오전눌림목(hour<=10 & change<=12 & range_pos<=0.25)", S1),
        ("S2 VWAP지지저변동(vwap_gap<=0.2 & width<=0.5 & change<=12 & pos<=0.4)", S2),
        ("S3 적정매수우위(imb 1.3~2.5 & range_pos<=0.35)", S3),
    ]:
        r = evaluate(rows, fn, EXIT_WINNER, cost)
        if not r:
            print(f"  [{name}] N=0")
            continue
        print(
            f"  [{name}]\n     N={r['n']} 승{r['win']:.1f}% gross_mean{r['gross_mean']:+.3f}% "
            f"net_mean{r['net_mean']:+.3f}% net_sum{r['net_sum']:+.2f}% {r['reasons']}"
        )

    print("\n===== 승자(S1) 일별 분해 =====")
    pocket = [r for r in rows if S1(r)]
    for d in sorted(set(r["date"] for r in pocket)):
        sub = [r for r in pocket if r["date"] == d]
        r = evaluate(sub, lambda x: True, EXIT_WINNER, cost)
        print(
            f"  {d}: N={r['n']:2d} 승{r['win']:5.1f}% gross{r['gross_mean']:+.3f}% net{r['net_mean']:+.3f}%"
        )

    print("\n===== 승자(S1) 비용 민감도 =====")
    for c in (0.0035, 0.0030, 0.0025, 0.0020):
        r = evaluate(pocket, lambda x: True, EXIT_WINNER, c)
        print(
            f"  비용{c * 100:.2f}%: net_mean{r['net_mean']:+.3f}%/건 net_sum{r['net_sum']:+.2f}%"
        )

    print("\n===== 선택도 검증 (필터가 손익을 변별하는가) =====")
    morning_rb = [
        r for r in rows if r["hour"] <= 10 and r.get("range_position", 9) <= 0.4
    ]
    rejected = [r for r in morning_rb if not S1(r)]
    rk = evaluate(pocket, lambda x: True, EXIT_WINNER, cost)
    rr = evaluate(rejected, lambda x: True, EXIT_WINNER, cost)
    print(f"  통과 {rk['n']}행: net{rk['net_mean']:+.3f}% (승{rk['win']:.0f}%)")
    if rr:
        print(
            f"  탈락 {rr['n']}행: net{rr['net_mean']:+.3f}% (승{rr['win']:.0f}%) <- 걸러낸 게 옳은가"
        )
    print(
        "\n  ※ 표본 얇음(signal_shadow 2026-05-22 캡처 도입 이후). 운영 전 forward 검증 필수."
    )


async def main():
    import argparse
    import os

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--cost", type=float, default=0.0025)
    args = p.parse_args()

    url = os.getenv("DATABASE_URL")
    if not url:
        pw = os.environ.get("POSTGRES_PASSWORD", "")
        url = f"postgresql+asyncpg://soronprfbs1227:{pw}@postgres:5432/auto_stock"
    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)
    async with sm() as db:
        rows = await load(db, args.days)
    await engine.dispose()
    report(rows, args.cost)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
