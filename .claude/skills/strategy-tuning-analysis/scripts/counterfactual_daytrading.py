"""데이트레이딩 장중 청산정책 반사실(counterfactual) 시뮬레이터.

counterfactual_scalping.py(틱 전진가격)·counterfactual_daily.py(일봉)의 인트라데이 대응물.
daytrading은 인트라데이라 일봉 모델이 안 맞아 기존 두 도구가 다루지 못한다(스킬 문서가 '분봉
부족으로 반사실 불가'로 적은 영역). price_history가 tick 단위로 조밀(2026-03-30~)하므로
실제 라운드트립의 장중 경로를 리플레이해 청산정책을 비교할 수 있다.

auto-stock-api 컨테이너에서 실행 (app 모듈 + DB 접근):
    docker cp counterfactual_daytrading.py auto-stock-api:/app/cfd.py
    docker exec -w /app auto-stock-api python cfd.py            # 기본 --mode real
옵션: --mode real|mock|all (기본 real). ⚠ mock은 유령체결로 체결가가 시세와 불일치 →
      리플레이 무효(세아메카닉스 buy 6140 vs 동시각 시세 5640~5950). 분석은 real만 유효.

방법(보수적): 실제 체결(trade)로 라운드트립을 만들고, 실제 청산가/시각을 ground-truth
베이스라인으로 둔다. 진입→실제청산 사이의 price_history tick을 순차로 걸으며, 대안 청산
정책이 '실제 청산보다 더 일찍' 트리거됐을지 본다. 트리거되면 그 tick 가격으로 청산, 아니면
실제 청산가 유지. → VWAP 재구성 없이 가격/고점/시간 기반 레버(트레일링·시간익절·되밀림가드)의
효과만 정량화. 모든 정책이 동일 round-trip·동일 비용을 공유하므로 상대비교는 수수료-불변.

한계(출력 풋노트에도 표기):
  ① 단일 lot 모델 — 실제 분할익절(+2.5%/40%)을 미반영. peak>=+2.5% 행은 ★로 표시(왜곡구간).
  ② 공통 STOP=-2.2% 고정 — 실제 매니저는 fixed -2.2%와 ATR×2.0 중 wider(더 낮은 가격)를
     쓰므로 변동성 종목 라이브 stop은 더 넓다. 즉 이 도구 stop은 라이브보다 타이트(보수).
  ③ 실제 지배 청산인 vwap_exit(그레이스5분+확인봉2)·post_partial은 모델링 안 함 — BASE(실제)만
     라이브 룰의 결과이고, trail/time/giveback은 '현재 라이브에 없는 가상 대안'이다.
  ④ time 정책은 '컷오프 이전 진입' 포지션에만 적용(컷오프 이후 진입은 무손상) — 라이브 entry
     blackout(14:00~)과 정합하며 컷오프-이후-진입 본전 cherry-pick 편향 제거.
  ⑤ 실제 청산 이후 경로 미관찰 → give-back 회피효과는 하한(보수). gross pnl%(수수료 별도).
  ⑥ real 표본 작음 — 시점 파라미터(13:00/13:30/14:00) 확정 근거 부족, forward 검증 전 운영 금지.
"""

import argparse
import asyncio
import os
from datetime import time as dtime, timedelta, timezone

from sqlalchemy import text
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

KST = timezone(timedelta(hours=9))

RT_SQL = """
WITH rt AS (
  SELECT stock_code, max(stock_name) nm,
    (created_at AT TIME ZONE 'Asia/Seoul')::date d, trading_mode tm,
    sum(CASE WHEN side='buy'  THEN price*quantity ELSE 0 END)::numeric buy_amt,
    sum(CASE WHEN side='buy'  THEN quantity ELSE 0 END) buy_qty,
    sum(CASE WHEN side='sell' THEN price*quantity ELSE 0 END)::numeric sell_amt,
    sum(CASE WHEN side='sell' THEN quantity ELSE 0 END) sell_qty,
    min(CASE WHEN side='buy'  THEN created_at END) entry_t,
    max(CASE WHEN side='sell' THEN created_at END) exit_t
  FROM trade
  WHERE strategy_type='daytrading' AND status IN ('filled','simulated','unconfirmed')
  GROUP BY 1,3,4
)
SELECT stock_code, nm, tm, entry_t, exit_t,
       buy_amt/NULLIF(buy_qty,0) AS buy_px,
       sell_amt/NULLIF(sell_qty,0) AS sell_px
FROM rt
WHERE buy_qty>0 AND sell_qty>0 AND exit_t IS NOT NULL
ORDER BY entry_t;
"""

TICKS_SQL = """
SELECT recorded_at, price
FROM price_history
WHERE stock_code = :sc AND recorded_at BETWEEN :t0 AND :t1 AND price > 0
ORDER BY recorded_at;
"""

STOP_PCT = -0.022  # 라이브 손절(고정분; ATR-wider는 한계②)
FULL_TP = 0.045  # 라이브 2차 전량 익절


def sim_policy(ticks, entry_ts, buy_px, actual_exit_px, policy):
    """ticks: [(recorded_at_utc, price)] 진입~실제청산. 정책 트리거시 그 가격, 아니면 실제청산가.
    공통으로 하드 stop(-2.2%)·full_tp(+4.5%) 우선. time 정책은 컷오프 이전 진입에만 적용(한계④)."""
    entry_kst = (entry_ts + timedelta(hours=9)).time()
    peak = 0.0
    for ts, px in ticks:
        pnl = (px - buy_px) / buy_px
        if pnl > peak:
            peak = pnl
        if pnl <= STOP_PCT:
            return pnl, "stop"
        if pnl >= FULL_TP:
            return pnl, "full_tp"
        k = policy["kind"]
        if k == "trail":
            if peak >= policy["act"] and (peak - pnl) >= policy["drop"]:
                return pnl, "trail"
        elif k == "giveback":
            if pnl > 0 and peak >= policy["min_peak"] and (peak - pnl) >= policy["drop"]:
                return pnl, "giveback"
        elif k in ("time", "time_or_trail"):
            if k == "time_or_trail" and peak >= policy["act"] and (peak - pnl) >= policy["drop"]:
                return pnl, "trail"
            # 컷오프 이전에 진입한 포지션만 — 컷오프 이후 진입은 time 정책 무손상(한계④)
            if entry_kst < policy["at"]:
                kst_t = (ts + timedelta(hours=9)).time()
                if kst_t >= policy["at"] and pnl >= policy["min_profit"]:
                    return pnl, "time"
    return (actual_exit_px - buy_px) / buy_px, "actual"


POLICIES = {
    "BASE(actual)": None,
    "trail 2.5/1.5(현행)": {"kind": "trail", "act": 0.025, "drop": 0.015},
    "trail 2.0/1.0": {"kind": "trail", "act": 0.020, "drop": 0.010},
    "trail 1.5/1.0": {"kind": "trail", "act": 0.015, "drop": 0.010},
    "trail 1.0/0.75": {"kind": "trail", "act": 0.010, "drop": 0.0075},
    "giveback p>0 d1.0": {"kind": "giveback", "min_peak": 0.010, "drop": 0.010},
    "time 13:00 p>0": {"kind": "time", "at": dtime(13, 0), "min_profit": 0.0},
    "time 13:30 p>0": {"kind": "time", "at": dtime(13, 30), "min_profit": 0.0},
    "time 14:00 p>0": {"kind": "time", "at": dtime(14, 0), "min_profit": 0.0},
}


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["real", "mock", "all"], default="real")
    args = ap.parse_args()

    url = os.getenv("DATABASE_URL")
    if not url:
        pw = os.environ.get("POSTGRES_PASSWORD", "")
        url = f"postgresql+asyncpg://soronprfbs1227:{pw}@postgres:5432/auto_stock"
    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)

    async with sm() as db:
        rows = (await db.execute(text(RT_SQL))).mappings().all()
        rts = []
        for r in rows:
            if args.mode != "all" and r["tm"] != args.mode:
                continue
            ticks = (
                await db.execute(text(TICKS_SQL), {"sc": r["stock_code"], "t0": r["entry_t"], "t1": r["exit_t"]})
            ).all()
            rts.append({**dict(r), "ticks": [(t[0], float(t[1])) for t in ticks]})
    await engine.dispose()

    print(f"\n===== daytrading 장중 청산정책 카운터팩추얼 (mode={args.mode}) =====")
    if args.mode != "real":
        print(
            "  ⚠⚠ mock 라운드트립 포함 — 유령체결로 체결가가 시세와 불일치하여 리플레이 무효."
            " 결과 신뢰 불가, real 전용 분석만 의미 있음(스킬 주의)."
        )
    print(f"라운드트립 {len(rts)}건 | 베이스라인=실제 체결 net | 정책=진입~실제청산 경로 리플레이(보수)")
    print("  ★=peak>=+2.5%(분할익절 발동권, 단일lot 모델 왜곡구간 — 한계①)\n")

    agg = {name: {"sum": 0.0, "win": 0, "n": 0, "fired": 0} for name in POLICIES}
    per_trade = []
    for rt in rts:
        bpx = float(rt["buy_px"])
        spx = float(rt["sell_px"])
        actual_net = (spx - bpx) / bpx
        peak = max([(p - bpx) / bpx for _, p in rt["ticks"]], default=actual_net)
        row = {
            "nm": rt["nm"][:14],
            "entry": (rt["entry_t"] + timedelta(hours=9)).strftime("%m-%d %H:%M"),
            "actual": actual_net,
            "peak": peak,
            "policies": {},
        }
        for name, pol in POLICIES.items():
            if pol is None or not rt["ticks"]:
                net, why = actual_net, "actual"
            else:
                net, why = sim_policy(rt["ticks"], rt["entry_t"], bpx, spx, pol)
            agg[name]["sum"] += net
            agg[name]["n"] += 1
            agg[name]["win"] += 1 if net > 0 else 0
            agg[name]["fired"] += 1 if why != "actual" else 0
            row["policies"][name] = (net, why)
        per_trade.append(row)

    print(f"{'정책':22} {'net합%':>8} {'평균%':>7} {'승률':>7} {'발동':>5}   Δ베이스")
    base_sum = agg["BASE(actual)"]["sum"]
    for name in POLICIES:
        a = agg[name]
        d = a["sum"] - base_sum
        ds = "" if name == "BASE(actual)" else f"  {d * 100:+.2f}%p"
        print(
            f"{name:22} {a['sum'] * 100:>8.2f} {a['sum'] / a['n'] * 100:>7.2f} "
            f"{a['win']}/{a['n']:<4} {a['fired']:>4}{ds}"
        )

    print("\n----- 케이스별 net% (고점 도달했으나 손실로 끝난 give-back 우선) -----")
    show = ["BASE(actual)", "trail 1.5/1.0", "time 13:00 p>0", "time 13:30 p>0", "time 14:00 p>0"]
    hdr = f"{'종목':16}{'진입':12}{'고점%':>7} "
    for s in show:
        hdr += f"{s.replace(' p>0', '').replace('BASE(actual)', 'BASE')[:10]:>11}"
    print(hdr)
    for row in sorted(per_trade, key=lambda r: r["actual"]):
        if row["peak"] < 0.013 and row["actual"] > 0:
            continue
        mark = "★" if row["peak"] >= 0.025 else " "
        line = f"{row['nm']:16}{row['entry']:12}{row['peak'] * 100:>6.2f}{mark}"
        for s in show:
            line += f"{row['policies'][s][0] * 100:>11.2f}"
        print(line)

    print("\n===== [한계] =====")
    print("  ① 단일 lot — 분할익절(+2.5%/40%) 미반영. ★행은 왜곡 가능(actual이 분할 블렌드).")
    print("  ② STOP=-2.2% 고정 — 라이브는 ATR×2.0 wider stop이라 더 넓음(이 도구가 더 타이트=보수).")
    print("  ③ vwap_exit/post_partial(라이브 지배 청산) 미모델 — BASE만 라이브 결과, trail/time은 가상 대안.")
    print("  ④ time 정책은 컷오프 이전 진입에만 적용(컷오프 이후 진입 무손상).")
    print("  ⑤ 실제청산 이후 경로 미관찰(보수). gross%(수수료 별도). ⑥ real 표본 작음 — 운영 전 forward 검증 필수.")


if __name__ == "__main__":
    asyncio.run(main())
