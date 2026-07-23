"""DART 전용 정적 유니버스 빌드 (KIS 시세 TR 권한 불가 우회) — 1회성 실행 스크립트.

KIS 계정에 inquire-price/search-stock-info 권한이 없어(EGW00121) 시가총액을
조회할 수 없다. DART 재무제표 매출액(자기자본 폴백)으로 규모를 대체해
fundamental_universe 를 채운다. KIS 를 전혀 사용하지 않는다.

사용법(backend 디렉토리에서):
    .venv/bin/python scripts/build_static_universe.py [--top-n 300] [--base-year 2025]
"""

from __future__ import annotations

import argparse
import asyncio
from datetime import datetime, timezone

import app.bootstrap  # noqa: F401  (KST 타임스탬프 로깅)
from app.common.database import async_session_factory, engine
from app.external.dart.fundamentals import DartFundamentalsClient
from app.worker.fundamental.static_universe import build_static_universe


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    default_base_year = str(datetime.now(timezone.utc).year - 1)
    parser = argparse.ArgumentParser(description="DART 전용 정적 유니버스 빌드")
    parser.add_argument("--top-n", type=int, default=300)
    parser.add_argument("--base-year", type=str, default=default_base_year)
    return parser.parse_args(argv)


async def main(top_n: int, base_year: str) -> None:
    dart = DartFundamentalsClient()
    try:
        async with async_session_factory() as session:
            inserted = await build_static_universe(dart, session, base_year=base_year, top_n=top_n)
        print(f"inserted={inserted}")
    finally:
        await engine.dispose()


if __name__ == "__main__":
    args = _parse_args()
    asyncio.run(main(args.top_n, args.base_year))
