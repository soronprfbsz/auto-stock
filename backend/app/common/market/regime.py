"""전일 미국장 레짐 게이트 — breakout/pullback 진입 직전 전일 US(SPX) 수익률 체크.

전일 미국장(SPX close-to-close)이 threshold 미만으로 하락했으면 당일 진입을 보류한다.
오버나이트 일봉 롱 모멘텀 전략(breakout·pullback)이 전일 US 하락 후 익일 갭다운에 먹히는
패턴을 차단. `config.scanner` 로 전략별 제어(기본 비활성 — 키 부재 시 게이트 OFF).

근거: 2026-06-26 `counterfactual_daily.py --regime` 백테스트 — breakout(N=182) 전일 SPX<0
진입 차단 시 건당 net -0.149%→+0.037%(부호전환), pullback(N=33) US tercile 단조(저 -2.80%/
고 +0.29%). closing_price 는 무신호라 미적용. in-sample·forward-gate(검증 후 활성화).

게이트는 같은 trading day 의 모든 종목에 공통 적용된다(전일 US 수익률은 종목 무관 단일값).
US 지수는 KST 06시 마감이라 국장 진입(종가매수·오전) 전에 확정 — 룩어헤드 없음(strict-less).
"""

from __future__ import annotations

from datetime import date
from typing import Any

import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.market_index.models import MarketIndexDaily

logger = structlog.get_logger()

# config.scanner 키
US_REGIME_GATE_KEY = "regime_us_gate_enabled"  # bool, 기본 false(키 부재=OFF)
US_REGIME_THRESHOLD_KEY = "regime_us_threshold"  # float, 기본 0.0 (이 미만이면 차단)


async def prior_us_return(db: AsyncSession, *, as_of: date, index_code: str = "SPX") -> float | None:
    """as_of(진입일, KST date) 직전 US 세션의 close-to-close 수익률.

    trade_date < as_of(strict-less, 룩어헤드 차단)인 최근 2개 종가로 계산. 진입 시점에
    이미 확정된 직전 미국장만 사용. 데이터 2개 미만이면 None.
    """
    rows = (
        (
            await db.execute(
                select(MarketIndexDaily.close_price)
                .where(
                    MarketIndexDaily.index_code == index_code,
                    MarketIndexDaily.trade_date < as_of,
                )
                .order_by(MarketIndexDaily.trade_date.desc())
                .limit(2)
            )
        )
        .scalars()
        .all()
    )
    if len(rows) < 2 or rows[1] <= 0:
        return None
    return (rows[0] - rows[1]) / rows[1]


async def us_regime_blocks_entry(
    db: AsyncSession, scanner_cfg: dict[str, Any], *, as_of: date | None = None
) -> tuple[bool, float | None]:
    """레짐 게이트가 진입을 차단해야 하는지. 반환: (차단여부, 전일 US 수익률|None).

    config.scanner 의 게이트가 켜져 있고(`regime_us_gate_enabled`) 전일 US 수익률이
    threshold(`regime_us_threshold`, 기본 0.0) 미만이면 (True, ret). 비활성이면 조회 없이
    (False, None). 활성이나 지수 데이터 부족이면 **fail-open** (False, None) — 데이터
    공백이 매매를 막지 않도록(지수 적재 지연·장애 대비).
    """
    if not scanner_cfg.get(US_REGIME_GATE_KEY):
        return False, None
    if as_of is None:
        from app.common.market.timezone import now_kst

        as_of = now_kst().date()
    ret = await prior_us_return(db, as_of=as_of)
    if ret is None:
        return False, None
    threshold = float(scanner_cfg.get(US_REGIME_THRESHOLD_KEY, 0.0))
    return ret < threshold, ret
