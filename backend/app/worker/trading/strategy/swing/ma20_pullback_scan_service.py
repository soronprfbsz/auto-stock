"""MA20 눌림목 스캔 서비스 — SwingEngine과 API 엔드포인트에서 공유.

shadow_vpvr_strategies.entry_ma20_pullback 룰을 운영에 정확 재현.
1차 도입은 AI 평가 단계 생략(momentum_score >= min_score면 후보 등록). 운영 모니터링 후 AI 통합 검토.
"""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from uuid import uuid4

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.domains.disclosure.models import Disclosure
from app.domains.stock.master_loader import load_stock_master
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.trading.strategy.swing.ma20_pullback_scorer import Ma20PullbackScorer

logger = structlog.get_logger()

_STRATEGY_TYPE = "swing_ma20_pullback"
_DEFAULT_UNIVERSE_LIMIT = 100
_DEFAULT_MIN_SCORE = 30


@dataclass
class Ma20PullbackCandidate:
    stock_code: str
    corp_name: str
    momentum_score: float
    ma20_diff_pct: float
    volume_ratio: float
    rebound_pct: float
    current_price: int
    ai_verdict: str  # "buy_ok" | "already_registered"
    detail: str


class Ma20PullbackScanService:
    """MA20 눌림목 스캔 — SwingEngine과 수동 스캔 라우터에서 공유.

    백테스트와 동일한 진입 룰만 적용. AI 평가는 1차 도입 시 생략(추후 통합 검토).
    """

    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict,
    ) -> None:
        self._db = db
        self._redis = redis_client
        self._cfg = strategy_config
        ma_cfg = strategy_config.get("ma20_pullback", {})
        self._scorer = Ma20PullbackScorer(
            ma20_tolerance=ma_cfg.get("ma20_tolerance", 0.02),
            vol_ratio_min=ma_cfg.get("vol_ratio_min", 1.3),
            near_52w_low_factor=ma_cfg.get("near_52w_low_factor", 1.03),
        )
        self._scan_universe_limit = strategy_config.get("scan_universe_limit", _DEFAULT_UNIVERSE_LIMIT)
        self._trading_mode: str = "mock"

    async def _get_kis_stock(self) -> KisDomesticStock:
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        return KisDomesticStock(KisRestClient(auth))

    async def run(self) -> list[Ma20PullbackCandidate]:
        """스캔 실행 — Disclosure 테이블에 후보 저장, scan_log/scan_detail 기록."""
        self._trading_mode = await get_trading_mode(self._redis)
        logger.info(
            "MA20 눌림목 스캔 시작",
            strategy=_STRATEGY_TYPE,
            scan_universe_limit=self._scan_universe_limit,
        )

        from app.domains.setting.repositories import SettingRepository

        strategy_config_id = await SettingRepository(self._db).find_config_id_by_strategy_type(_STRATEGY_TYPE)

        kis_stock = await self._get_kis_stock()

        # ── 유니버스 결정: KOSPI 마스터 → 코드순 상위 N ────────────────────
        universe: list[dict] = []
        try:
            all_stocks = await load_stock_master()
            kospi_stocks = sorted(
                [s for s in all_stocks if s["market"] == "kospi"],
                key=lambda x: x["code"],
            )
            universe = kospi_stocks[: self._scan_universe_limit]
            logger.info(
                "MA20 눌림목 유니버스 (마스터)",
                strategy=_STRATEGY_TYPE,
                total_kospi=len(kospi_stocks),
                universe_size=len(universe),
            )
        except Exception as e:
            logger.warning(
                "마스터 로드 실패, KIS 등락률/거래량 순위 fallback",
                strategy=_STRATEGY_TYPE,
                error=str(e),
            )

        if not universe:
            rank_items: list = []
            try:
                rank_items.extend(await kis_stock.get_change_rank(is_upper=True, count=self._scan_universe_limit))
            except Exception as e:
                logger.warning("등락률 상위 조회 실패", strategy=_STRATEGY_TYPE, error=str(e))
            try:
                lower_rank = await kis_stock.get_change_rank(is_upper=False, count=self._scan_universe_limit)
                seen = {r.stock_code for r in rank_items}
                rank_items.extend(r for r in lower_rank if r.stock_code not in seen)
            except Exception as e:
                logger.warning("등락률 하위 조회 실패", strategy=_STRATEGY_TYPE, error=str(e))
            try:
                vol_rank = await kis_stock.get_volume_rank()
                seen = {r.stock_code for r in rank_items}
                rank_items.extend(r for r in vol_rank if r.stock_code not in seen)
            except Exception as e:
                logger.warning("거래량 상위 조회 실패", strategy=_STRATEGY_TYPE, error=str(e))
            universe = [{"code": r.stock_code, "name": r.stock_name or r.stock_code} for r in rank_items]

        if not universe:
            logger.info("MA20 눌림목 스캔: 대상 종목 없음", strategy=_STRATEGY_TYPE)
            from app.common.logging.scan_logger import record_scan

            await record_scan(
                self._db,
                _STRATEGY_TYPE,
                status="no_data",
                message="대상 종목 없음",
                strategy_config_id=strategy_config_id,
                trading_mode=self._trading_mode,
            )
            return []

        min_score = self._cfg.get("min_ma20_pullback_score", _DEFAULT_MIN_SCORE)
        today_str = datetime.now(KST).strftime("%Y%m%d")

        # ── Phase 1: KIS 일봉 조회 + 스코어링 ─────────────────────────
        passed: list[dict] = []
        candidates: list[Ma20PullbackCandidate] = []
        filter_stats = {"data_fail": 0, "score_none": 0, "score_low": 0, "pass": 0}
        rejected_stocks: list[dict] = []

        for idx, item in enumerate(universe):
            stock_code = item["code"]
            stock_name = item.get("name") or stock_code
            if idx > 0:
                await asyncio.sleep(0.5)
            try:
                daily_prices = await kis_stock.get_daily_price(stock_code, period="D")
                if not daily_prices or len(daily_prices) < 21:
                    filter_stats["data_fail"] += 1
                    rejected_stocks.append(
                        {
                            "stock_code": stock_code,
                            "stock_name": stock_name,
                            "reason": "insufficient_daily_history",
                            "detail": f"need=21 got={len(daily_prices) if daily_prices else 0}",
                        }
                    )
                    continue

                candles = [
                    {
                        "open": c.open_price,
                        "high": c.high_price,
                        "low": c.low_price,
                        "close": c.close_price,
                        "volume": c.volume,
                    }
                    for c in daily_prices
                ]
                result = self._scorer.score(stock_code, candles)
                if result is None:
                    filter_stats["score_none"] += 1
                    reject_detail = self._scorer.last_reject_reason or "unknown"
                    reason_tag = reject_detail.split("(")[0] or "score_none"
                    rejected_stocks.append(
                        {
                            "stock_code": stock_code,
                            "stock_name": stock_name,
                            "reason": reason_tag,
                            "detail": reject_detail,
                        }
                    )
                    continue
                if result.momentum_score < min_score:
                    filter_stats["score_low"] += 1
                    rejected_stocks.append(
                        {
                            "stock_code": stock_code,
                            "stock_name": stock_name,
                            "reason": "score_below_min",
                            "detail": f"score={result.momentum_score:.1f}<min={min_score}",
                        }
                    )
                    continue
                filter_stats["pass"] += 1

                # 이미 오늘 등록된 후보면 already_registered로 분류
                existing = (
                    await self._db.execute(
                        select(Disclosure).where(
                            Disclosure.stock_code == stock_code,
                            Disclosure.is_actionable == True,  # noqa: E712
                            Disclosure.entered_at.is_(None),
                            Disclosure.rcept_dt == today_str,
                            Disclosure.trading_mode == self._trading_mode,
                        )
                    )
                ).scalar_one_or_none()
                if existing:
                    candidates.append(
                        Ma20PullbackCandidate(
                            stock_code=stock_code,
                            corp_name=stock_name,
                            momentum_score=result.momentum_score,
                            ma20_diff_pct=result.ma20_diff_pct,
                            volume_ratio=result.volume_ratio,
                            rebound_pct=result.rebound_pct,
                            current_price=result.current_price,
                            ai_verdict="already_registered",
                            detail=result.detail,
                        )
                    )
                    continue

                passed.append(
                    {
                        "stock_code": stock_code,
                        "corp_name": stock_name,
                        "result": result,
                        "ai_score": min(100, int(result.momentum_score)),
                    }
                )
            except Exception as e:
                logger.error(
                    "MA20 눌림목 스캔 개별 실패",
                    strategy=_STRATEGY_TYPE,
                    stock_code=stock_code,
                    error=str(e),
                )
                rejected_stocks.append(
                    {
                        "stock_code": stock_code,
                        "stock_name": stock_name,
                        "reason": "evaluation_error",
                        "detail": str(e)[:150],
                    }
                )

        logger.info(
            "MA20 눌림목 스캔 필터 결과",
            strategy=_STRATEGY_TYPE,
            universe_size=len(universe),
            data_fail=filter_stats["data_fail"],
            score_none=filter_stats["score_none"],
            score_low=filter_stats["score_low"],
            passed=filter_stats["pass"],
        )

        # ── Phase 2: Disclosure 행 생성 + 후보 목록 작성 ──────────────
        report_tag = "[MA20눌림목]"
        for p in passed:
            r = p["result"]
            report_nm = f"{report_tag} MA20={r.ma20_diff_pct:+.2%} vol={r.volume_ratio:.2f}× 반등 +{r.rebound_pct:.2%}"
            self._db.add(
                Disclosure(
                    strategy_config_id=strategy_config_id,
                    stock_code=p["stock_code"],
                    corp_name=p["corp_name"],
                    corp_cls="Y",
                    report_nm=report_nm[:80],
                    rcept_no=f"ma20_pullback_{p['stock_code']}_{today_str}",
                    rcept_dt=today_str,
                    ai_score=p["ai_score"],
                    ai_sentiment="positive",
                    ai_reasoning=r.detail[:500],
                    event_type="other",
                    entry_score=p["ai_score"],
                    scan_price=r.current_price,
                    is_actionable=True,
                    trading_mode=self._trading_mode,
                )
            )
            candidates.append(
                Ma20PullbackCandidate(
                    stock_code=p["stock_code"],
                    corp_name=p["corp_name"],
                    momentum_score=r.momentum_score,
                    ma20_diff_pct=r.ma20_diff_pct,
                    volume_ratio=r.volume_ratio,
                    rebound_pct=r.rebound_pct,
                    current_price=r.current_price,
                    ai_verdict="buy_ok",
                    detail=r.detail,
                )
            )
            logger.info(
                "MA20 눌림목 매수 후보",
                strategy=_STRATEGY_TYPE,
                stock_code=p["stock_code"],
                corp_name=p["corp_name"],
                score=r.momentum_score,
                ma20_diff=f"{r.ma20_diff_pct:+.2%}",
                volume_ratio=f"{r.volume_ratio:.2f}",
            )

        await self._db.commit()

        new_candidates = [c for c in candidates if c.ai_verdict != "already_registered"]
        from app.common.logging.scan_logger import record_scan

        scan_log = await record_scan(
            self._db,
            _STRATEGY_TYPE,
            total_checked=len(universe),
            candidates_found=filter_stats["pass"],
            filter_passed=len(candidates),
            candidates_passed=len(new_candidates),
            message=f"{len(universe)}종목 스캔 → {len(new_candidates)}건 후보",
            strategy_config_id=strategy_config_id,
            trading_mode=self._trading_mode,
        )
        if scan_log is None:
            return candidates

        from app.common.logging.scan_detail_logger import record_scan_detail

        # quality_block (탈락 종목) phase 기록
        for r in rejected_stocks:
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=r["stock_code"],
                stock_name=r["stock_name"],
                phase="quality_block",
                block_reason=r["reason"],
                detail=r["detail"],
                trading_mode=self._trading_mode,
                strategy_type=_STRATEGY_TYPE,
                pipeline_id=str(uuid4()),
            )

        # candidate phase 기록 (스코어 통과 종목 = 후보)
        for c in candidates:
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.corp_name,
                phase="candidate",
                score=c.momentum_score,
                detail=c.detail[:200],
                trading_mode=self._trading_mode,
                strategy_type=_STRATEGY_TYPE,
                pipeline_id=str(uuid4()),
            )

        await self._db.commit()

        logger.info(
            "MA20 눌림목 스캔 완료",
            strategy=_STRATEGY_TYPE,
            candidates=len(new_candidates),
            rejected=len(rejected_stocks),
        )
        return candidates
