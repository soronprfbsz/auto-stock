"""신규 스캘핑 전략 백테스트 — "오전 눌림목/VWAP 회귀" 후보 검증.

scan_detail scalping 행 중 **풀 틱 피처(context object) + forward price** 보유분
(주로 signal_shadow near-miss 캡처)에 청산룰을 재생해 가상 실현 손익을 라벨링하고,
여러 진입 필터(전략)×매도전략별 net ROI 를 비교한다.

발견(2026-05-27):
    - 진입: 오전(KST≤10시) & change_pct≤12(과열차단) & (range_position≤0.25 OR
      vwap_day_gap≤0) 가 net 흑자 구간. 오전 시간대가 수익의 결정적 동인
      (오후·임펄스추격·강체결강도 단독은 전부 net 음수).
    - 매도: **고정 120초 보유 + 보호 SL -0.6%**(조기 TP/be_plus 없음)가
      타이트 SL(-0.3%)+조기익절보다 우수 — 노이즈 휩쏘를 피하고 2분 바운스를 끝까지 수취.

counterfactual_scalping.py 와 차이:
    - phase 를 signal/entry 에 한정하지 않고 signal_shadow 까지 포함(피처 분산 확보)
    - 파생 지표(vwap 이격·임펄스비) 계산, 진입=다중피처 조합, 청산 파라미터화
    - 왕복비용 차감 net 손익 평가(25bp 현실·30bp 보수)

auto-stock-api 컨테이너 안에서 실행:
    docker cp scalping_morning_pullback_backtest.py auto-stock-api:/app/
    docker exec -w /app auto-stock-api python scalping_morning_pullback_backtest.py

옵션: --days N (최근 N일), --cost 0.0025 (왕복비용)

한계:
    - 라벨 모집단 = 틱피처+forward 보유 행만(현재 ~360). signal_shadow 캡처 도입(2026-05-22)
      이후 누적분이라 표본이 얇고 최근에 쏠림 → 후보 발굴용, 운영 전 forward 검증 필수.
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
    """forward path에 청산룰 재생 → {pnl, reason, sec}.

    tp_pct 를 크게(예 9), be_plus_sec 를 크게(예 9999) 주면 해당 규칙 비활성화 →
    "고정 timeout 보유 + SL 만" 매도전략을 표현할 수 있다.
    """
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
    d = dict(ctx)
    vd, v60 = ctx.get("vwap_day"), ctx.get("vwap_60s")
    d["vwap_day_gap"] = (p0 - vd) / vd * 100 if vd else None
    d["vwap_60s_gap"] = (p0 - v60) / v60 * 100 if v60 else None
    trn, trb = ctx.get("tick_rate_now"), ctx.get("tick_rate_baseline")
    d["impulse_ratio"] = (trn / trb) if (trn and trb and trb > 0) else None
    return d


# ── 진입 전략 (rec -> bool) ─────────────────────────────────
def _morning(r):
    return r["hour"] <= 10


def S1(r):  # 오전 눌림목 — 깊은 레인지 바닥
    return (
        _morning(r)
        and r.get("change_pct", 99) <= 12
        and r.get("range_position", 9) <= 0.25
    )


def S2_vwap(r):  # 오전 VWAP 회귀 — 당일 VWAP 이하 (S1과 다른 진입축)
    return (
        _morning(r)
        and r.get("change_pct", 99) <= 12
        and r.get("vwap_day_gap") is not None
        and r["vwap_day_gap"] <= 0
    )


def UNION(r):  # 오전 통합 (S1 ∪ S2) — S1을 부분집합으로 포함
    return (
        _morning(r)
        and r.get("change_pct", 99) <= 12
        and (
            r.get("range_position", 9) <= 0.25
            or (r.get("vwap_day_gap") is not None and r["vwap_day_gap"] <= 0)
        )
    )


# ── 매도 전략 ───────────────────────────────────────────────
SELL_NEW = dict(
    timeout_sec=120, tp_pct=9, sl_pct=-0.006, be_plus_sec=9999
)  # 고정120s 보유 + SL-0.6%
SELL_OLD = dict(
    timeout_sec=120, tp_pct=0.020, sl_pct=-0.003
)  # TO120/TP2.0/SL-0.3 (1차안)


def evaluate(rows, ent, sell, cost):
    kept = [r for r in rows if ent(r)]
    sims = [simulate_exit(r["p0"], r["fwd"], **sell) for r in kept]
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
        "net_mean": gm - cost * 100,
        "net_sum": (gm - cost * 100) * n,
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
    rows = []
    for row in (await db.execute(select(ScanDetail).where(*where))).scalars().all():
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
        rows.append(rec)
    return rows


def report(rows, cost):
    print("# 신규 스캘핑 백테스트 — 오전 눌림목/VWAP 회귀 후보")
    print(f"라벨 모집단: {len(rows)}행  |  왕복비용 {cost * 100:.2f}%\n")

    print("===== 진입전략 × 매도전략 (net%) =====")
    print(
        f"  {'전략':28s} {'매도':22s} {'N':>4} {'승률':>6} {'gross':>8} {'net':>8} {'net_sum':>8}"
    )
    entries = [
        ("S1 오전눌림목(pos<=0.25)", S1),
        ("S2 오전VWAP회귀(gap<=0)", S2_vwap),
        ("UNION 오전(S1+S2)", UNION),
    ]
    sells = [
        ("고정120s+SL-0.6%(신규)", SELL_NEW),
        ("TO120/TP2.0/SL-0.3(1차)", SELL_OLD),
    ]
    for ename, efn in entries:
        for sname, skw in sells:
            r = evaluate(rows, efn, skw, cost)
            if not r:
                continue
            flag = " O" if r["net_mean"] > 0 else ""
            print(
                f"  {ename:28s} {sname:22s} {r['n']:>4} {r['win']:>5.1f}% "
                f"{r['gross_mean']:>+7.3f}% {r['net_mean']:>+7.3f}% {r['net_sum']:>+7.2f}%{flag}"
            )

    print("\n===== UNION x 신규매도 일별 분해 =====")
    pocket = [r for r in rows if UNION(r)]
    for d in sorted(set(r["date"] for r in pocket)):
        sub = [r for r in pocket if r["date"] == d]
        r = evaluate(sub, lambda x: True, SELL_NEW, cost)
        print(
            f"  {d}: N={r['n']:2d} 승{r['win']:5.1f}% gross{r['gross_mean']:+.3f}% net{r['net_mean']:+.3f}%"
        )

    print("\n===== UNION x 신규매도 비용 민감도 =====")
    for c in (0.0035, 0.0030, 0.0025, 0.0020):
        r = evaluate(pocket, lambda x: True, SELL_NEW, c)
        print(
            f"  비용{c * 100:.2f}%: net_mean{r['net_mean']:+.3f}%/건 net_sum{r['net_sum']:+.2f}%"
        )

    print(
        "\n  ※ 표본 얇음(signal_shadow 2026-05-22 캡처 도입 이후, 4거래일). 운영 전 forward 검증 필수."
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
