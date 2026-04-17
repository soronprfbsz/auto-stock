"""scalping_momentum candidate 생산자.

기존 `domains.screener.services.StockScreener` (scalping 전용) 와 collector 의
`_sync_subscription_loop` 는 **건드리지 않는다**. 대신 이 모듈이 엔진 내부에서
주기적으로 호출되어:

    1. KIS 거래량/등락률 순위 조회 → 합집합 후보 생성
    2. 동적 필터 (전일 대비 등락률 0.5~5% / 거래량 급증 배수) 적용
    3. ScanLog + ScanDetail 에 `strategy='scalping_momentum', phase='candidate'` 로 기록
    4. collector 의 SUBSCRIBE_REQUEST_CHANNEL 로 publish → WebSocket 자동 구독

이를 통해 collector.py 파일은 전혀 수정하지 않으면서 scalping_momentum 전용
유니버스가 Redis tick stream 으로 흘러들어오게 된다 (기존 daytrading 엔진이
쓰는 패턴과 동일).

정배열(MA5>MA20>MA60) 은 순위 API 응답만으로는 판정 불가하므로 이 단계에서는
거래량/등락률만 필터링한다. 정배열은 엔진의 `EntryRuleEvaluator` 가 5분봉
buffer 기반으로 판정하는 것이 기존 아키텍처와 일관적이다.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from uuid import uuid4

import redis.asyncio as aioredis
import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.logging.scan_detail_logger import record_scan_detail
from app.common.logging.scan_logger import record_scan
from app.common.stock.resolver import ensure_stock_registered
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.models import RankItem
from app.worker.trading.core.defaults import SUBSCRIBE_REQUEST_CHANNEL
from app.worker.trading.strategy.scalping_momentum.config import ScreenerConfig

if TYPE_CHECKING:
    pass

logger = structlog.get_logger().bind(strategy="scalping_momentum")

STRATEGY_TYPE = "scalping_momentum"
SOURCE_TAG = "scalping_momentum"


def _volume_ratio_to_kis_pct(ratio: float) -> float:
    """volume_ratio (예: 2.5배) → KIS RankItem.volume_change_rate (% 상승률, 150).

    scalping 의 `VolumeSpikeFilter` 가 기본값 100.0 을 "2배 이상" 으로 사용하는
    사실(seeds.py 주석)에서 역산: N배 = (N - 1) × 100%.
    """
    return max(0.0, (ratio - 1.0) * 100.0)


@dataclass
class CandidateResult:
    """생산된 candidate 의 요약 (로깅/테스트 확인용)."""

    total_checked: int
    passed: int
    codes: list[str]
    pipeline_ids: dict[str, str] = field(default_factory=dict)  # stock_code → pipeline_id


def filter_candidates(
    rank_items: list[RankItem],
    screener_config: ScreenerConfig,
    rejection_counts: dict[str, int] | None = None,
) -> list[RankItem]:
    """동적 필터 — change_rate 와 volume_change_rate 만으로 후보 걸러내기.

    정배열/섹터 모멘텀은 여기서 판정하지 않는다. 정배열은 엔진의 5분봉 buffer
    기반 `EntryRuleEvaluator` 가, 섹터 모멘텀은 PM G3 로 비활성.

    rejection_counts 를 전달하면 필터별 탈락 수를 채워 준다.
    """
    rej = rejection_counts if rejection_counts is not None else {}
    rej.setdefault("change_rate_low", 0)
    rej.setdefault("change_rate_high", 0)
    rej.setdefault("volume_ratio", 0)

    dyn = screener_config.dynamic_filter
    min_volume_kis_pct = _volume_ratio_to_kis_pct(dyn.volume_ratio_min)

    # 중복 제거 (volume_rank ∪ change_rank)
    seen: set[str] = set()
    unique: list[RankItem] = []
    for item in rank_items:
        if item.stock_code in seen:
            continue
        seen.add(item.stock_code)
        unique.append(item)

    result: list[RankItem] = []
    for item in unique:
        # RankItem.change_rate 는 % 단위 (예: 2.5 = +2.5%)
        change_pct = item.change_rate / 100.0
        if change_pct < dyn.price_vs_prev_close_min_pct:
            rej["change_rate_low"] += 1
            continue
        if change_pct > dyn.price_vs_prev_close_max_pct:
            rej["change_rate_high"] += 1
            continue

        if item.volume_change_rate < min_volume_kis_pct:
            rej["volume_ratio"] += 1
            continue

        result.append(item)
        if len(result) >= screener_config.universe_size:
            break

    return result


async def produce_candidates(
    db: AsyncSession,
    redis: aioredis.Redis,
    kis_stock: KisDomesticStock,
    screener_config: ScreenerConfig,
    trading_mode: str,
    *,
    publish_subscription: bool = True,
) -> CandidateResult:
    """한 사이클의 scalping_momentum candidate 를 생산한다.

    Args:
        db: 엔진 DB 세션 (ScanLog/ScanDetail 기록용)
        redis: 구독 요청 publish 용
        kis_stock: KIS REST 클라이언트 (volume/change rank 조회)
        screener_config: ScreenerConfig (동적 필터 임계값)
        trading_mode: "mock" | "real"
        publish_subscription: True 면 SUBSCRIBE_REQUEST_CHANNEL 로 구독 요청 publish
    """
    volume_ranks: list[RankItem] = []
    change_ranks: list[RankItem] = []

    try:
        volume_ranks = await kis_stock.get_volume_rank()
    except Exception as e:
        logger.warning("거래량 순위 API 실패", error=str(e))

    try:
        change_ranks = await kis_stock.get_change_rank()
    except Exception as e:
        logger.warning("등락률 순위 API 실패", error=str(e))

    if not volume_ranks and not change_ranks:
        return CandidateResult(total_checked=0, passed=0, codes=[])

    rejection_counts: dict[str, int] = {}
    candidates = filter_candidates(volume_ranks + change_ranks, screener_config, rejection_counts)
    total = len({r.stock_code for r in volume_ranks + change_ranks})

    # ScanLog + ScanDetail 기록
    try:
        rej_parts = [f"{k} {v}" for k, v in rejection_counts.items() if v > 0]
        rej_summary = f" | 탈락: {', '.join(rej_parts)}" if rej_parts else ""
        scan_log = await record_scan(
            db,
            STRATEGY_TYPE,
            total_checked=total,
            candidates_found=len(candidates),
            candidates_passed=len(candidates),
            filter_passed=len(candidates),
            message=f"{total}종목 스캔 → {len(candidates)}건 모멘텀 후보{rej_summary}",
            trading_mode=trading_mode,
        )
        pipe_map: dict[str, str] = {}
        if candidates and scan_log:
            for c in candidates:
                await ensure_stock_registered(db, c.stock_code, c.stock_name)
                pipe_id = str(uuid4())
                pipe_map[c.stock_code] = pipe_id
                await record_scan_detail(
                    db,
                    scan_log_id=scan_log.id,
                    stock_code=c.stock_code,
                    stock_name=c.stock_name,
                    phase="candidate",
                    score=None,
                    detail=(
                        f"change={c.change_rate:+.2f}% vol_ratio={c.volume_change_rate:.0f}% | scalping_momentum 후보"
                    ),
                    price_at_event=c.current_price,
                    context={
                        "volume_change_rate": c.volume_change_rate,
                        "change_rate": c.change_rate,
                    },
                    strategy_type=STRATEGY_TYPE,
                    trading_mode=trading_mode,
                    pipeline_id=pipe_id,
                )
        await db.commit()
    except Exception as e:
        logger.warning("scalping_momentum ScanLog 기록 실패", error=str(e))
        try:
            await db.rollback()
        except Exception:
            pass

    # WebSocket 구독 요청 publish — collector 의 external_subscribe_loop 가 처리
    if publish_subscription and candidates:
        try:
            codes = [c.stock_code for c in candidates]
            await redis.publish(
                SUBSCRIBE_REQUEST_CHANNEL,
                json.dumps({"codes": codes, "source": SOURCE_TAG, "force": False}),
            )
        except Exception as e:
            logger.warning("scalping_momentum 구독 요청 publish 실패", error=str(e))

    result_codes = [c.stock_code for c in candidates]
    logger.info(
        "scalping_momentum candidate 생산",
        total=total,
        passed=len(candidates),
        sample=result_codes[:5],
    )
    return CandidateResult(total_checked=total, passed=len(candidates), codes=result_codes, pipeline_ids=pipe_map)
