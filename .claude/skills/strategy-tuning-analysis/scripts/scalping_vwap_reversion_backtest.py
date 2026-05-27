"""신규 후보 백테스트 — "오전 VWAP 회귀 5분 바운스" (노이즈-강건 재탐색).

배경: −0.6% 타이트 손절 스캘핑이 틱 노이즈에 휩쓸려 net 음수(백테스트 3점 샘플링이
손절 과소평가) → 중단. 재탐색 방향:
  1. 호라이즌 확장(1~10분) — price_after_5m/10m 신뢰 가능(긴 보유엔 유효).
  2. 노이즈-강건 청산 — 타이트 SL 폐기, 넓은 SL(−2%, 재난용)·time-only(무손절 N분).
     SL은 비관적(60..600s 어느 시점이든 터치 시 실제가 청산)으로 평가해 노이즈 휩쏘 반영.

발견: 오전 & change≤12 & range_position≤0.25 & 당일VWAP 근처(≤0.2%) + 5분 보유 →
  net +0.34%/건(gross +0.59%, 승 66%). 5분이 스윗스팟(3/10분은 음수). 조기 TP는 독.
  넓은 SL(−2%)은 무손절과 net 동일(노이즈가 안 닿음). 단 표본 3거래일·체제의존 → forward 검증 필수.

auto-stock-api 컨테이너에서 실행:
    docker cp scalping_vwap_reversion_backtest.py auto-stock-api:/app/
    docker exec -w /app auto-stock-api python scalping_vwap_reversion_backtest.py
옵션: --days N / --cost 0.0025 / --hold 300(보유초) / --sl -0.02(재난손절, 0=무손절)

한계: intrabar 5점(60/120/180/300/600s) 근사, signal_shadow near-miss 기반, 슬리피지 미반영.
P&L은 forward price(실제 시장가)라 mock/real 무관 풀링.
"""

from __future__ import annotations

import statistics

ALL_PTS = (60, 120, 180, 300, 600)


def derive(ctx, p0):
    d = dict(ctx)
    vd = ctx.get("vwap_day")
    d["vwap_day_gap"] = (p0 - vd) / vd * 100 if vd else None
    return d


def ret(r, sec):
    p = r["fwd"].get(sec)
    return (p - r["p0"]) / r["p0"] if p else None


def exit_pnl(r, hold_sec, sl):
    """hold_sec 보유 후 시장가 청산. sl(음수)이면 60..hold 어느 시점이든 터치 시 실제가 청산(비관)."""
    if sl is not None:
        for sec in ALL_PTS:
            if sec > hold_sec:
                break
            pct = ret(r, sec)
            if pct is not None and pct <= sl:
                return pct
    return ret(r, hold_sec)


# ── 진입 전략 ──
def C1(r):  # 최강
    return (
        r["hour"] <= 10
        and r.get("change_pct", 99) <= 12
        and r.get("range_position", 9) <= 0.25
        and r.get("vwap_day_gap") is not None
        and r["vwap_day_gap"] <= 0.2
    )


def C2(r):  # 더 보수 (change≤10)
    return C1(r) and r.get("change_pct", 99) <= 10


def C3(r):  # 넓은 진입 (range≤0.4 & vwap≤0)
    return (
        r["hour"] <= 10
        and r.get("change_pct", 99) <= 12
        and r.get("range_position", 9) <= 0.4
        and r.get("vwap_day_gap") is not None
        and r["vwap_day_gap"] <= 0.0
    )


def evaluate(rows, ent, hold, sl, cost):
    kept = [r for r in rows if ent(r)]
    pnls = [exit_pnl(r, hold, sl) for r in kept]
    pnls = [p for p in pnls if p is not None]
    n = len(pnls)
    if n == 0:
        return None
    gm = statistics.mean(pnls) * 100
    win = sum(1 for p in pnls if p > 0) / n * 100
    return {
        "n": n,
        "win": win,
        "gross": gm,
        "net": gm - cost * 100,
        "netsum": (gm - cost * 100) * n,
        "worst": min(pnls) * 100,
        "pnls": pnls,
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
            | ScanDetail.price_after_5m.isnot(None)
            | ScanDetail.price_after_10m.isnot(None)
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
        rec = derive(ctx, p0)
        rec["p0"] = p0
        rec["fwd"] = {
            60: row.price_after_1m,
            120: row.price_after_2m,
            180: row.price_after_3m,
            300: row.price_after_5m,
            600: row.price_after_10m,
        }
        ts = row.created_at.astimezone(KST)
        rec["hour"] = ts.hour
        rec["date"] = ts.strftime("%Y-%m-%d")
        rows.append(rec)
    return rows


def report(rows, hold, sl, cost):
    sl_lab = "무손절" if not sl else f"재난SL{sl * 100:.1f}%"
    print("# 오전 VWAP 회귀 바운스 백테스트")
    print(
        f"라벨 모집단 {len(rows)}행 | 보유 {hold}s | {sl_lab} | 비용 {cost * 100:.2f}%\n"
    )

    print("===== 후보 × 일별 net =====")
    days = sorted(set(r["date"] for r in rows))
    for name, fn in [
        ("C1 오전·ch<=12·range<=0.25·vwap<=0.2", C1),
        ("C2 오전·ch<=10·range<=0.25·vwap<=0.2", C2),
        ("C3 오전·ch<=12·range<=0.4·vwap<=0", C3),
    ]:
        e = evaluate(rows, fn, hold, sl, cost)
        if not e:
            print(f"  [{name}] N=0")
            continue
        daily = []
        for d in days:
            de = evaluate([r for r in rows if r["date"] == d], fn, hold, sl, cost)
            daily.append(
                f"{d[5:]}:{de['net']:+.2f}(N{de['n']})" if de else f"{d[5:]}:-"
            )
        print(
            f"  [{name}]\n     N={e['n']} 승{e['win']:.0f}% gross{e['gross']:+.3f}% net{e['net']:+.3f}% 최악{e['worst']:+.2f}% | {' '.join(daily)}"
        )

    print("\n===== C1 호라이즌 비교 (재난SL−2%) =====")
    for h in (60, 120, 180, 300, 600):
        e = evaluate(rows, C1, h, -0.02, cost)
        if e:
            print(
                f"  {h // 60}분: N={e['n']} net{e['net']:+.3f}% gross{e['gross']:+.3f}%"
            )

    print(
        "\n  ※ 표본 3거래일·체제의존(평균회귀) — forward 검증 필수. 넓은 SL이 노이즈에 안 닿는 게 핵심."
    )


async def main():
    import argparse
    import os

    from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

    p = argparse.ArgumentParser()
    p.add_argument("--days", type=int, default=None)
    p.add_argument("--cost", type=float, default=0.0025)
    p.add_argument("--hold", type=int, default=300)
    p.add_argument("--sl", type=float, default=-0.02)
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
    report(rows, args.hold, (args.sl if args.sl < 0 else None), args.cost)


if __name__ == "__main__":
    import asyncio

    asyncio.run(main())
