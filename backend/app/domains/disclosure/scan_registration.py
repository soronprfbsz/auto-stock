"""스캔 후보를 Disclosure(entry 픽업용 마커)로 등록하는 공용 헬퍼.

자동 스캔 엔진(closing_price/breakout, pullback)이 공유한다.
rcept_no 는 `{prefix}_{stock_code}_{today}` 로 결정적이라 같은 날 같은 종목을
재스캔하면 `(rcept_no, trading_mode)` unique 제약과 충돌한다. 장중 매 사이클
반복 스캔되는 breakout 에서 이 충돌이 flush 시 IntegrityError → 세션 전체 롤백 →
엔진 사이클 전체 실패로 이어졌다. 사전 SELECT 로 이미 등록된 종목은 skip 한다
(UPSERT 대신 — setting.routers._register_manual_scan_disclosures 와 동일 전략).
"""

from datetime import datetime

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.common.stock.resolver import ensure_stock_registered
from app.domains.disclosure.models import Disclosure
from app.domains.disclosure.score_utils import clamp_score_100


async def register_scan_candidate_disclosures(
    db: AsyncSession,
    *,
    prefix: str,
    tag: str,
    candidates: list,
    trading_mode: str,
    strategy_config_id,
) -> int:
    """후보를 Disclosure 에 추가한다. commit 은 호출자 책임.

    같은 날 같은 종목(`{prefix}_{code}_{today}`, trading_mode)이 이미 등록돼 있으면
    skip 하여 unique 제약 충돌을 회피한다. 등록한 건수를 반환.
    """
    if not candidates:
        return 0

    today_str = datetime.now(KST).strftime("%Y%m%d")
    existing = await db.execute(
        select(Disclosure.stock_code).where(
            Disclosure.rcept_no.like(f"{prefix}_%_{today_str}"),
            Disclosure.trading_mode == trading_mode,
        )
    )
    already = {row[0] for row in existing.all()}

    registered = 0
    for c in candidates:
        if c.stock_code in already:
            continue
        normalized_score = int(clamp_score_100(c.score) or 0)
        await ensure_stock_registered(db, c.stock_code, c.stock_name)
        db.add(
            Disclosure(
                strategy_config_id=strategy_config_id,
                stock_code=c.stock_code,
                corp_name=c.stock_name,
                corp_cls="Y",
                report_nm=f"{tag} {c.detail[:60]}",
                rcept_no=f"{prefix}_{c.stock_code}_{today_str}",
                rcept_dt=today_str,
                ai_score=normalized_score,
                ai_sentiment="positive",
                ai_reasoning=c.detail[:500],
                event_type="other",
                entry_score=normalized_score,
                scan_price=c.current_price,
                is_actionable=True,
                trading_mode=trading_mode,
            )
        )
        already.add(c.stock_code)  # 같은 배치 내 중복(동일 rcept_no)도 방어
        registered += 1
    return registered
