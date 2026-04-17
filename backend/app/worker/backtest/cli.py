"""백테스트 CLI

사용법:
    # 1단계: 데이터 수집 (DART 공시 + 일봉)
    python -m app.worker.backtest.cli collect --start 2024-01-01 --end 2025-12-31

    # 2단계: 프록시 스코어링 + 시뮬레이션 + 리포트
    python -m app.worker.backtest.cli run --start 2024-01-01 --end 2025-12-31 \\
        --min-score 70 --holding-days 20
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import date, datetime
from pathlib import Path

import pandas as pd
import structlog

from app.external.dart.client import DartClient
from app.worker.backtest.earnings_surprise.data_collector import (
    collect_daily_prices,
    collect_disclosures,
    fetch_disclosure_bodies,
)
from app.worker.backtest.earnings_surprise.reporter import generate_report
from app.worker.backtest.earnings_surprise.score_proxy import score_disclosures_df
from app.worker.backtest.earnings_surprise.simulator import TradeConfig, simulate_trades

logger = structlog.get_logger()

DATA_DIR = Path(__file__).parent / "data"


def _parse_date(s: str) -> date:
    return datetime.strptime(s, "%Y-%m-%d").date()


async def cmd_collect(args: argparse.Namespace) -> None:
    """DART 공시 + 일봉 수집 → Parquet"""
    start = _parse_date(args.start)
    end = _parse_date(args.end)

    disclosures_path = DATA_DIR / f"disclosures_{args.start}_{args.end}.csv"
    bodies_path = DATA_DIR / f"disclosures_with_body_{args.start}_{args.end}.csv"
    prices_path = DATA_DIR / f"prices_{args.start}_{args.end}.csv"

    # 1. DART 공시 수집
    dart = DartClient()
    if not disclosures_path.exists() or args.force:
        df_disc = await collect_disclosures(dart, start, end, disclosures_path)
    else:
        df_disc = pd.read_csv(disclosures_path, dtype={"stock_code": str, "corp_code": str})
        logger.info("공시 캐시 사용", path=str(disclosures_path), rows=len(df_disc))

    # 2. 본문 수집 (긍정 공시만)
    if not bodies_path.exists() or args.force:
        df_body = await fetch_disclosure_bodies(dart, df_disc, bodies_path, concurrency=3)
    else:
        df_body = pd.read_csv(bodies_path, dtype={"stock_code": str, "corp_code": str})
        logger.info("본문 캐시 사용", path=str(bodies_path), rows=len(df_body))

    # 3. 일봉 수집 (종목 전체 중복 제거)
    if not prices_path.exists() or args.force:
        codes = set(df_disc["stock_code"].dropna().astype(str).unique())
        # 공시 시점 기준 ±60일 커버를 위해 범위 확장
        from datetime import timedelta

        price_start = start - timedelta(days=10)
        price_end = end + timedelta(days=70)
        collect_daily_prices(codes, price_start, price_end, prices_path)
    else:
        logger.info("일봉 캐시 사용", path=str(prices_path))

    print(f"\n✅ 수집 완료:")
    print(f"   공시: {disclosures_path}")
    print(f"   본문: {bodies_path}")
    print(f"   일봉: {prices_path}\n")


def cmd_run(args: argparse.Namespace) -> None:
    """스코어링 + 시뮬레이션 + 리포트"""
    start = _parse_date(args.start)
    end = _parse_date(args.end)

    bodies_path = DATA_DIR / f"disclosures_with_body_{args.start}_{args.end}.csv"
    prices_path = DATA_DIR / f"prices_{args.start}_{args.end}.csv"

    if not bodies_path.exists() or not prices_path.exists():
        print(f"❌ 데이터 파일 없음. 먼저 'collect' 실행 필요: {bodies_path}")
        return

    print(f"📂 로딩: {bodies_path}")
    df_body = pd.read_csv(bodies_path, dtype={"stock_code": str, "corp_code": str})
    print(f"📂 로딩: {prices_path}")
    df_prices = pd.read_csv(prices_path, dtype={"stock_code": str}, parse_dates=["date"])

    # 스코어 계산
    print("🧮 프록시 스코어 계산 중...")
    df_scored = score_disclosures_df(df_body)

    # 시뮬레이션
    cfg = TradeConfig(
        min_score=args.min_score,
        holding_days=args.holding_days,
        target_pct=args.target_pct,
        stop_pct=args.stop_pct,
        trailing_peak_pct=args.trail_pct,
    )
    print(f"⚙️  시뮬레이션 (min_score={cfg.min_score}, holding={cfg.holding_days}일)...")
    df_trades = simulate_trades(df_scored, df_prices, cfg)

    # 리포트
    output_dir = DATA_DIR / f"report_{args.start}_{args.end}_s{args.min_score}_h{args.holding_days}"
    overall = generate_report(df_trades, output_dir)

    if overall.get("count", 0) == 0:
        print("❌ 시뮬레이션 결과 0건")
        return

    # 여러 보유기간 함께 비교 (옵션)
    if args.compare_holdings:
        print("\n🔄 보유기간 비교 실험...")
        comparison_rows = []
        for hd in [5, 10, 20, 40]:
            cfg2 = TradeConfig(
                min_score=args.min_score,
                holding_days=hd,
                target_pct=args.target_pct,
                stop_pct=args.stop_pct,
                trailing_peak_pct=args.trail_pct,
            )
            df_t = simulate_trades(df_scored, df_prices, cfg2)
            if df_t.empty:
                continue
            from app.worker.backtest.earnings_surprise.reporter import _summary_stats

            stats = _summary_stats(df_t)
            stats["holding_days"] = hd
            comparison_rows.append(stats)
        if comparison_rows:
            df_cmp = pd.DataFrame(comparison_rows)
            print("\n▶ 보유기간별 비교")
            print(df_cmp.to_string(index=False))
            df_cmp.to_csv(output_dir / "holding_comparison.csv", index=False, encoding="utf-8-sig")


def main() -> None:
    parser = argparse.ArgumentParser(description="Earnings Surprise Backtest")
    sub = parser.add_subparsers(dest="command", required=True)

    # collect
    p_collect = sub.add_parser("collect", help="DART 공시 + 일봉 수집")
    p_collect.add_argument("--start", required=True, help="YYYY-MM-DD")
    p_collect.add_argument("--end", required=True, help="YYYY-MM-DD")
    p_collect.add_argument("--force", action="store_true", help="캐시 무시하고 재수집")

    # run
    p_run = sub.add_parser("run", help="시뮬레이션 + 리포트")
    p_run.add_argument("--start", required=True, help="YYYY-MM-DD (수집 시 사용한 동일값)")
    p_run.add_argument("--end", required=True, help="YYYY-MM-DD")
    p_run.add_argument("--min-score", type=int, default=70)
    p_run.add_argument("--holding-days", type=int, default=20)
    p_run.add_argument("--target-pct", type=float, default=0.15)
    p_run.add_argument("--stop-pct", type=float, default=-0.08)
    p_run.add_argument("--trail-pct", type=float, default=-0.07)
    p_run.add_argument("--compare-holdings", action="store_true", help="5/10/20/40일 비교")

    args = parser.parse_args()

    if args.command == "collect":
        asyncio.run(cmd_collect(args))
    elif args.command == "run":
        cmd_run(args)


if __name__ == "__main__":
    main()
