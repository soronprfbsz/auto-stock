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
      --since YYYY-MM-DD 로 진입일(KST) 하한. --regime 으로 KOSPI 레짐 분할 출력.

방법(보수적): 실제 체결(trade)로 라운드트립을 만들고, 실제 청산가/시각을 ground-truth
베이스라인으로 둔다. 진입→실제청산 사이의 price_history tick을 순차로 걸으며, 대안 청산
정책이 '실제 청산보다 더 일찍' 트리거됐을지 본다. 트리거되면 그 tick 가격으로 청산, 아니면
실제 청산가 유지. → VWAP 재구성 없이 가격/고점/시간 기반 레버(트레일링·시간익절·되밀림가드)의
효과만 정량화. 모든 정책이 동일 round-trip·동일 비용을 공유하므로 상대비교는 수수료-불변.

2026-08-03 확장:
  - 틱을 라운드트립마다 조회하지 않고 **1회 배치 스캔**(price_history 인덱스 부재 대응).
  - **분할익절 다중 lot 모델** — 라이브 exit_manager 우선순위(손절 > 시간익절 > 분할 >
    전량익절 > 트레일링)를 그대로 재현해 tp1 인하안을 단일lot 왜곡 없이 평가.
  - **익절 레벨 스윕**(tp1 1.0~2.5%) + **손익분기 가드(BE)** + KOSPI 레짐 분할.

한계(출력 풋노트에도 표기):
  ① 공통 STOP=-2.2% 고정 — 실제 매니저는 fixed -2.2%와 ATR×2.0 중 wider(더 낮은 가격)를
     쓰므로 변동성 종목 라이브 stop은 더 넓다. 즉 이 도구 stop은 라이브보다 타이트(보수).
  ② 실제 지배 청산인 vwap_exit(그레이스5분+확인봉2)·post_partial은 모델링 안 함 — BASE(실제)만
     라이브 룰의 결과이고, 나머지는 '리플레이가 트리거하지 못하면 실제청산가로 폴백'한다.
  ③ time 정책은 '컷오프 이전 진입' 포지션에만 적용(컷오프 이후 진입은 무손상) — 라이브 entry
     blackout(14:00~)과 정합하며 컷오프-이후-진입 본전 cherry-pick 편향 제거.
  ④ 실제 청산 이후 경로 미관찰 → give-back 회피효과는 하한(보수). gross pnl%(수수료 별도,
     왕복 비용 ≈0.21% = 수수료 0.015%×2 + 거래세 0.18%).
  ⑤ 체결 가정 — 틱이 임계를 '터치'하면 그 가격에 전량 체결된다고 본다. 실제는 지정가 미체결
     위험이 있으므로 [D] 임계 상방 체류(틱수·초)를 함께 출력해 체결 현실성을 판정한다.
  ⑥ real 표본 작음 — forward 검증 전 운영 금지.
"""

import argparse
import asyncio
import os
from collections import defaultdict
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
SELECT stock_code, nm, tm, d, entry_t, exit_t,
       buy_amt/NULLIF(buy_qty,0) AS buy_px,
       sell_amt/NULLIF(sell_qty,0) AS sell_px
FROM rt
WHERE buy_qty>0 AND sell_qty>0 AND exit_t IS NOT NULL
ORDER BY entry_t;
"""

# price_history 는 (stock_code, recorded_at) 인덱스가 없어 라운드트립마다 조회하면
# 3GB 풀스캔이 N회 반복된다. 전 구간을 1회 스캔해 메모리에서 슬라이스한다.
TICKS_BATCH_SQL = """
SELECT stock_code, recorded_at, price
FROM price_history
WHERE recorded_at BETWEEN :t0 AND :t1 AND price > 0
  AND stock_code = ANY(:codes)
ORDER BY stock_code, recorded_at;
"""

REGIME_SQL = """
SELECT trade_date,
       close_price / NULLIF(lag(close_price) OVER (ORDER BY trade_date), 0) - 1 AS chg
FROM market_index_daily
WHERE index_code = 'KOSPI'
ORDER BY trade_date;
"""

STOP_PCT = -0.022  # 라이브 손절(고정분; ATR-wider는 한계①)
FULL_TP = 0.045  # 라이브 2차 전량 익절
ROUND_TRIP_COST = 0.0021  # 수수료 0.015%×2 + 거래세 0.18%


def sim(ticks, entry_ts, buy_px, actual_exit_px, pol):
    """라이브 exit_manager 우선순위를 재현한 다중 lot 리플레이.

    pol 키: tp1(분할 임계, None=미사용) / tp1_ratio / trail_act / trail_drop /
            be_arm(이 고점 도달 후 손익분기 가드) / time_at / time_min_profit
    반환: (net_pct, 마지막 청산사유)
    """
    actual_net = (actual_exit_px - buy_px) / buy_px
    if not ticks:
        return actual_net, "actual"

    entry_kst = (entry_ts + timedelta(hours=9)).time()
    peak = 0.0
    remain = 1.0  # 잔량 비중
    realized = 0.0  # 이미 확정한 lot 의 가중 손익
    partial_done = False
    tp1 = pol.get("tp1")
    tp1_ratio = pol.get("tp1_ratio", 0.4)
    be_arm = pol.get("be_arm")

    for ts, px in ticks:
        pnl = (px - buy_px) / buy_px
        if pnl > peak:
            peak = pnl

        # 1. 손절 (최우선)
        if pnl <= STOP_PCT:
            return realized + remain * pnl, "stop"

        # 1-b. 손익분기 가드 — 고점이 be_arm 도달 후 본전선까지 되밀리면 잔량 청산.
        if be_arm is not None and peak >= be_arm and pnl <= ROUND_TRIP_COST:
            return realized + remain * pnl, "be_guard"

        # 2. 시간 익절 마감 (컷오프 이전 진입에만 — 한계③)
        if pol.get("time_at") and entry_kst < pol["time_at"]:
            if pol["time_min_profit"] < pnl < FULL_TP:
                if (ts + timedelta(hours=9)).time() >= pol["time_at"]:
                    return realized + remain * pnl, "time"

        # 3. 1차 분할 익절 (latched 포함: 고점이 임계 도달 + 현재 pnl>0)
        if tp1 and not partial_done and pnl < FULL_TP:
            if (pnl >= tp1 or (peak >= tp1 and pnl > 0)) and pnl > ROUND_TRIP_COST:
                realized += remain * tp1_ratio * pnl
                remain *= 1.0 - tp1_ratio
                partial_done = True
                if remain <= 1e-9:
                    return realized, "partial_full"
                continue

        # 4. 2차 전량 익절
        if pnl >= FULL_TP:
            return realized + remain * pnl, "full_tp"

        # 5. 트레일링 (잔량 전량)
        if (
            pol.get("trail_act")
            and peak >= pol["trail_act"]
            and (peak - pnl) >= pol["trail_drop"]
        ):
            return realized + remain * pnl, "trail"

    return realized + remain * actual_net, "actual"


LIVE = {
    "tp1": 0.025,
    "tp1_ratio": 0.4,
    "trail_act": 0.025,
    "trail_drop": 0.015,
    "time_at": dtime(14, 0),
    "time_min_profit": 0.003,
}


def variant(**kw):
    p = dict(LIVE)
    p.update(kw)
    return p


LIVE_NAME = "LIVE모델(tp1 2.5/trail 2.5-1.5)"

POLICIES = {
    "BASE(actual)": None,
    LIVE_NAME: variant(),
    "tp1 2.0%": variant(tp1=0.020),
    "tp1 1.5%": variant(tp1=0.015),
    "tp1 1.0%": variant(tp1=0.010),
    "trail 2.0/1.0": variant(trail_act=0.020, trail_drop=0.010),
    "trail 1.5/1.0": variant(trail_act=0.015, trail_drop=0.010),
    "trail 1.0/0.6": variant(trail_act=0.010, trail_drop=0.006),
    "tp1 1.5 + trail 1.5/1.0": variant(tp1=0.015, trail_act=0.015, trail_drop=0.010),
    "tp1 1.5 + trail 1.5/0.6": variant(tp1=0.015, trail_act=0.015, trail_drop=0.006),
    # config 키만으로 BE가드를 근사하는 후보군(trailing_stop.activation/drop). 코드 배포 불필요.
    "trail 1.0/1.0": variant(trail_act=0.010, trail_drop=0.010),
    "tp1 1.5 + trail 1.0/1.0": variant(tp1=0.015, trail_act=0.010, trail_drop=0.010),
    "tp1 1.5 + trail 1.0/0.8": variant(tp1=0.015, trail_act=0.010, trail_drop=0.008),
    "tp1 1.0 + trail 1.0/1.0": variant(tp1=0.010, trail_act=0.010, trail_drop=0.010),
    "BE가드 peak>=1.0%": variant(be_arm=0.010),
    "BE가드 peak>=1.5%": variant(be_arm=0.015),
    "BE가드1.0 + tp1 1.5": variant(be_arm=0.010, tp1=0.015),
    "전량TP 1.5%(hard)": variant(tp1=0.015, tp1_ratio=1.0),
    "전량TP 2.0%(hard)": variant(tp1=0.020, tp1_ratio=1.0),
}

TRADE_COLS = [
    "BASE(actual)",
    "tp1 1.5%",
    "tp1 1.5 + trail 1.5/1.0",
    "BE가드 peak>=1.0%",
    "tp1 1.5 + trail 1.0/1.0",
    "전량TP 1.5%(hard)",
]


def run(subset, title=None):
    """정책별 집계 출력. 반환: (agg, per_trade rows)"""
    agg = {n: {"sum": 0.0, "win": 0, "n": 0, "fired": 0} for n in POLICIES}
    rows_out = []
    for rt in subset:
        bpx, spx = float(rt["buy_px"]), float(rt["sell_px"])
        actual_net = (spx - bpx) / bpx
        peak = max([(p - bpx) / bpx for _, p in rt["ticks"]], default=actual_net)
        peak = max(peak, actual_net)  # 틱 결손 보정: 실제 체결가는 도달했던 가격
        row = {
            "nm": rt["nm"][:14],
            "d": str(rt["d"]),
            "entry": (rt["entry_t"] + timedelta(hours=9)).strftime("%m-%d %H:%M"),
            "actual": actual_net,
            "peak": peak,
            "pol": {},
        }
        for name, pol in POLICIES.items():
            net, why = (
                (actual_net, "actual")
                if pol is None
                else sim(rt["ticks"], rt["entry_t"], bpx, spx, pol)
            )
            a = agg[name]
            a["sum"] += net
            a["n"] += 1
            a["win"] += 1 if net > ROUND_TRIP_COST else 0
            a["fired"] += 1 if why != "actual" else 0
            row["pol"][name] = (net, why)
        rows_out.append(row)

    if title:
        print(f"\n--- {title} (N={len(subset)}) ---")
    print(
        f"{'정책':32} {'net합%':>8} {'평균%':>7} {'승(비용후)':>9} {'발동':>5}   Δ베이스"
    )
    base = agg["BASE(actual)"]["sum"]
    live = agg[LIVE_NAME]["sum"]
    for name in POLICIES:
        a = agg[name]
        ds = "" if name == "BASE(actual)" else f"  {(a['sum'] - base) * 100:+.2f}%p"
        dl = (
            ""
            if name in ("BASE(actual)", LIVE_NAME)
            else f"  {(a['sum'] - live) * 100:+.2f}%p"
        )
        print(
            f"{name:32} {a['sum'] * 100:>8.2f} {a['sum'] / a['n'] * 100:>7.2f} "
            f"{a['win']}/{a['n']:<6} {a['fired']:>4}{ds:>11}{dl:>11}"
        )
    return agg, rows_out


def stats(per_trade, seed=20260803, iters=2000):
    """Δ(정책 − LIVE모델)의 표본 견고성.

    파라미터 변경의 순효과는 BASE(actual)가 아니라 **LIVE모델** 대비로 봐야 한다 —
    BASE 대비 Δ에는 '미모델 청산(vwap_exit 등)을 리플레이가 대체해서 생긴 이득'이
    섞여 있어 파라미터 효과가 부풀려진다.

    출력: 변화 건수(개선/악화), paired bootstrap 95% CI, 상위 기여 2건 제외 시 Δ합.
    """
    rng = __import__("random").Random(seed)
    print("\n----- [S] Δ(정책 − LIVE모델) 견고성 -----")
    print(
        f"{'정책':32}{'Δ합%p':>9}{'개선':>5}{'악화':>5}{'bootstrap 95% CI(합%p)':>26}{'상위2제외Δ':>11}"
    )
    for name in POLICIES:
        if name in ("BASE(actual)", LIVE_NAME):
            continue
        d = [r["pol"][name][0] - r["pol"][LIVE_NAME][0] for r in per_trade]
        nz = [x for x in d if abs(x) > 1e-9]
        boots = []
        for _ in range(iters):
            boots.append(sum(rng.choice(d) for _ in range(len(d))))
        boots.sort()
        lo, hi = boots[int(iters * 0.025)], boots[int(iters * 0.975)]
        trimmed = sum(sorted(d, key=abs)[:-2])
        print(
            f"{name:32}{sum(d) * 100:>9.2f}{sum(1 for x in nz if x > 0):>5}"
            f"{sum(1 for x in nz if x < 0):>5}"
            f"{f'[{lo * 100:+.2f}, {hi * 100:+.2f}]':>26}{trimmed * 100:>11.2f}"
        )


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--mode", choices=["real", "mock", "all"], default="real")
    ap.add_argument("--since", default=None, help="진입일(KST) 하한 YYYY-MM-DD")
    ap.add_argument("--regime", action="store_true", help="KOSPI 레짐 분할 출력")
    args = ap.parse_args()

    url = os.getenv("DATABASE_URL")
    if not url:
        pw = os.environ.get("POSTGRES_PASSWORD", "")
        url = f"postgresql+asyncpg://soronprfbs1227:{pw}@postgres:5432/auto_stock"
    engine = create_async_engine(url)
    sm = async_sessionmaker(engine, expire_on_commit=False)

    async with sm() as db:
        rows = [
            r
            for r in (await db.execute(text(RT_SQL))).mappings().all()
            if (args.mode == "all" or r["tm"] == args.mode)
            and (not args.since or str(r["d"]) >= args.since)
        ]
        if not rows:
            print("라운드트립 0건")
            await engine.dispose()
            return

        codes = sorted({r["stock_code"] for r in rows})
        t0 = min(r["entry_t"] for r in rows)
        t1 = max(r["exit_t"] for r in rows)
        by_code = defaultdict(list)
        batch = await db.execute(
            text(TICKS_BATCH_SQL), {"t0": t0, "t1": t1, "codes": codes}
        )
        for sc, ts, px in batch.all():
            by_code[sc].append((ts, float(px)))

        regime = {}
        for d, chg in (await db.execute(text(REGIME_SQL))).all():
            regime[str(d)] = float(chg) if chg is not None else None

    await engine.dispose()

    rts = []
    for r in rows:
        ticks = [
            t
            for t in by_code.get(r["stock_code"], [])
            if r["entry_t"] <= t[0] <= r["exit_t"]
        ]
        rts.append({**dict(r), "ticks": ticks})

    print(
        f"\n===== daytrading 장중 청산정책 카운터팩추얼 (mode={args.mode}"
        f"{', since ' + args.since if args.since else ''}) ====="
    )
    if args.mode != "real":
        print(
            "  ⚠⚠ mock 포함 — 유령체결로 리플레이 무효. real 전용 분석만 의미 있음(스킬 주의)."
        )
    print(
        f"라운드트립 {len(rts)}건 | 베이스라인=실제 체결 net | 정책=진입~실제청산 경로 리플레이(보수)"
    )
    print(
        f"  왕복비용 ≈{ROUND_TRIP_COST:.2%} | STOP {STOP_PCT:.1%} | 전량익절 {FULL_TP:.1%}\n"
    )

    _, per_trade = run(rts)
    stats(per_trade)

    # 홀드아웃 — 앞/뒤 절반으로 갈라 in-sample 최적이 out-of-sample 로 넘어가는지 본다.
    half = len(rts) // 2
    for label, sub in (
        ("전반부(홀드아웃 학습)", rts[:half]),
        ("후반부(홀드아웃 검증)", rts[half:]),
    ):
        _, pt = run(sub, title=label)
        stats(pt)

    print("\n----- [T] 라운드트립별 (고점 오름차순) -----")
    hdr = f"{'종목':16}{'진입':12}{'고점%':>7}"
    for s in TRADE_COLS:
        hdr += f"{s.replace('(actual)', '').replace('(hard)', '')[:11]:>12}"
    print(hdr)
    for row in sorted(per_trade, key=lambda r: r["peak"]):
        line = f"{row['nm']:16}{row['entry']:12}{row['peak'] * 100:>7.2f}"
        for s in TRADE_COLS:
            line += f"{row['pol'][s][0] * 100:>12.2f}"
        print(line)

    print("\n----- [P] 고점 분포 (익절 임계가 실제로 무장되는 비율) -----")
    peaks = sorted(r["peak"] for r in per_trade)
    for th in (0.005, 0.010, 0.015, 0.020, 0.025, 0.030, 0.045):
        c = sum(1 for p in peaks if p >= th)
        print(
            f"  고점 >= {th * 100:>4.1f}% : {c:>3}/{len(peaks)} ({c / len(peaks) * 100:>5.1f}%)"
        )

    print("\n----- [D] 임계 상방 체류 (체결 현실성 — 한계⑤) -----")
    print(
        f"{'임계':>6} {'도달RT':>7} {'중앙 체류틱':>11} {'중앙 체류초':>11} {'최소 체류초':>11}"
    )
    for th in (0.010, 0.015, 0.020, 0.025):
        dwell_ticks, dwell_secs = [], []
        for rt in rts:
            bpx = float(rt["buy_px"])
            above = [ts for ts, p in rt["ticks"] if (p - bpx) / bpx >= th]
            if above:
                dwell_ticks.append(len(above))
                dwell_secs.append((above[-1] - above[0]).total_seconds())
        if dwell_ticks:
            dwell_ticks.sort()
            dwell_secs.sort()
            m = len(dwell_ticks) // 2
            print(
                f"{th * 100:>5.1f}% {len(dwell_ticks):>7} {dwell_ticks[m]:>11} "
                f"{dwell_secs[m]:>11.0f} {dwell_secs[0]:>11.0f}"
            )

    if args.regime:
        print("\n===== [R] KOSPI 레짐 분할 =====")
        print(
            "  * 당일 KOSPI = 사후 정보(게이트로 못 씀) / 전일 KOSPI = 진입 시점 기지 정보"
        )
        dates = sorted({str(r["d"]) for r in rts})
        keys = sorted(regime.keys())
        prev = {}
        for d in dates:
            earlier = [k for k in keys if k < d]
            prev[d] = regime[earlier[-1]] if earlier else None

        print(
            f"\n{'날짜':12}{'RT':>4}{'당일KOSPI%':>12}{'전일KOSPI%':>12}{'BASE평균%':>11}{'tp1_1.5평균%':>13}"
        )
        for d in dates:
            sub = [r for r in rts if str(r["d"]) == d]
            same, pv = regime.get(d), prev.get(d)
            b = sum(
                (float(r["sell_px"]) - float(r["buy_px"])) / float(r["buy_px"])
                for r in sub
            ) / len(sub)
            t15 = sum(
                sim(
                    r["ticks"],
                    r["entry_t"],
                    float(r["buy_px"]),
                    float(r["sell_px"]),
                    POLICIES["tp1 1.5%"],
                )[0]
                for r in sub
            ) / len(sub)
            print(
                f"{d:12}{len(sub):>4}{('n/a' if same is None else f'{same * 100:.2f}'):>12}"
                f"{('n/a' if pv is None else f'{pv * 100:.2f}'):>12}{b * 100:>11.2f}{t15 * 100:>13.2f}"
            )

        for label, pick in (
            ("전일 KOSPI < 0 (약세 다음날)", lambda d: (prev.get(d) or 0) < 0),
            ("전일 KOSPI >= 0", lambda d: (prev.get(d) or 0) >= 0),
            ("당일 KOSPI < 0 (사후)", lambda d: (regime.get(d) or 0) < 0),
            ("당일 KOSPI >= 0 (사후)", lambda d: (regime.get(d) or 0) >= 0),
        ):
            sub = [r for r in rts if pick(str(r["d"]))]
            if sub:
                run(sub, title=label)

    print("\n===== [한계] =====")
    print(
        "  ① STOP=-2.2% 고정 — 라이브는 ATR×2.0 wider stop이라 더 넓음(이 도구가 더 타이트=보수)."
    )
    print(
        "  ② vwap_exit/post_partial(라이브 지배 청산) 미모델 — 미트리거 시 실제청산가로 폴백."
    )
    print(
        "  ③ time 정책은 컷오프 이전 진입에만 적용. ④ 실제청산 이후 경로 미관찰(보수)."
    )
    print(
        "  ⑤ 임계 터치=체결 가정 — [D] 체류로 현실성 판정. ⑥ gross%(왕복비용 0.21% 별도)."
    )
    print("  ⑦ 동일 데이터 임계 탐색 = 과적합 위험. forward 검증 전 운영 금지.")


if __name__ == "__main__":
    asyncio.run(main())
