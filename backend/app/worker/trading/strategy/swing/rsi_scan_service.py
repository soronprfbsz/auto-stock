"""RSI 과매도 + 모멘텀 스캔 서비스 — SwingEngine과 API 엔드포인트에서 공유"""

import asyncio
from dataclasses import dataclass
from datetime import datetime

import redis.asyncio as aioredis
import structlog
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.common.market.timezone import KST
from app.common.notification.telegram import send_telegram
from app.domains.disclosure.models import Disclosure
from app.domains.stock.master_loader import load_stock_master
from app.external.kis.auth import KisAuth, get_trading_mode
from app.external.kis.domestic_stock import KisDomesticStock
from app.external.kis.rest_client import KisRestClient
from app.worker.trading.strategy.swing.rsi_momentum_scorer import RsiMomentumScorer

logger = structlog.get_logger()


@dataclass
class RsiScanCandidate:
    stock_code: str
    corp_name: str
    rsi: float
    is_new_crossover: bool
    momentum_score: float
    performance_3m: float
    bb_upper: float | None
    ai_verdict: str
    detail: str


class RsiMomentumScanService:
    """RSI 모멘텀 스캔 — SwingEngine._rsi_momentum_scan() 로직을 독립 서비스로 분리"""

    def __init__(
        self,
        db: AsyncSession,
        redis_client: aioredis.Redis,
        strategy_config: dict,
    ) -> None:
        self._db = db
        self._redis = redis_client
        self._cfg = strategy_config
        rsi_cfg = strategy_config.get("rsi_momentum", {})
        self._scorer = RsiMomentumScorer(
            min_rsi_threshold=rsi_cfg.get("rsi_threshold", 30.0),
            min_3m_performance=rsi_cfg.get("min_3m_performance", 0.0),
        )
        self._scan_universe_limit = strategy_config.get("scan_universe_limit", 300)
        self._market_regime: str = "normal"

    async def _get_kis_stock(self) -> KisDomesticStock:
        mode = await get_trading_mode(self._redis)
        auth = KisAuth(redis_client=self._redis, mode=mode)
        return KisDomesticStock(KisRestClient(auth))

    async def _get_vkospi(self, kis_stock: KisDomesticStock) -> float | None:
        try:
            prices = await kis_stock.get_daily_price("001S8000", period="D")
            return float(prices[0].close_price) if prices else None
        except Exception:
            return None

    async def run(self) -> list[RsiScanCandidate]:
        """스캔 실행 — 결과를 Disclosure 테이블에 저장하고 후보 목록 반환"""
        self._trading_mode = await get_trading_mode(self._redis)
        logger.info(
            "RSI 모멘텀 스캔 시작",
            strategy="swing_rsi_momentum",
            scan_universe_limit=self._scan_universe_limit,
        )

        # strategy_config_id 조회
        from app.domains.setting.repositories import SettingRepository

        strategy_config_id = await SettingRepository(self._db).find_config_id_by_strategy_type("swing_rsi_momentum")

        kis_stock = await self._get_kis_stock()

        # 스캔 유니버스: KOSPI 마스터 → 코드 순 정렬 → 상위 N개 (대형주 proxy)
        universe: list[dict] = []
        try:
            all_stocks = await load_stock_master()
            kospi_stocks = sorted(
                [s for s in all_stocks if s["market"] == "kospi"],
                key=lambda x: x["code"],
            )
            universe = kospi_stocks[: self._scan_universe_limit]
            logger.info(
                "RSI 모멘텀 스캔 유니버스 (마스터)",
                strategy="swing_rsi_momentum",
                total_kospi=len(kospi_stocks),
                universe_size=len(universe),
            )
        except Exception as e:
            logger.warning("마스터 로드 실패, 등락률/거래량 순위 fallback", strategy="swing_rsi_momentum", error=str(e))

        # fallback: 마스터 실패 시 기존 등락률/거래량 순위 사용
        if not universe:
            rank_items: list = []
            try:
                rank_items.extend(await kis_stock.get_change_rank(is_upper=True, count=self._scan_universe_limit))
            except Exception as e:
                logger.warning("등락률 상위 조회 실패", strategy="swing_rsi_momentum", error=str(e))
            try:
                lower_rank = await kis_stock.get_change_rank(is_upper=False, count=self._scan_universe_limit)
                seen = {r.stock_code for r in rank_items}
                rank_items.extend(r for r in lower_rank if r.stock_code not in seen)
            except Exception as e:
                logger.warning("등락률 하위 조회 실패", strategy="swing_rsi_momentum", error=str(e))
            try:
                vol_rank = await kis_stock.get_volume_rank()
                seen = {r.stock_code for r in rank_items}
                rank_items.extend(r for r in vol_rank if r.stock_code not in seen)
            except Exception as e:
                logger.warning("거래량 상위 조회 실패", strategy="swing_rsi_momentum", error=str(e))
            # RankItem → dict 변환 (이하 동일 인터페이스)
            universe = [{"code": r.stock_code, "name": r.stock_name or r.stock_code} for r in rank_items]

        if not universe:
            logger.info("RSI 모멘텀 스캔: 대상 종목 없음", strategy="swing_rsi_momentum")
            from app.common.logging.scan_logger import record_scan

            await record_scan(
                self._db,
                "swing_rsi_momentum",
                status="no_data",
                message="대상 종목 없음",
                strategy_config_id=strategy_config_id,
                trading_mode=self._trading_mode,
            )
            return []

        min_score = self._cfg.get("min_rsi_momentum_score", 30)
        candidates: list[RsiScanCandidate] = []
        today_str = datetime.now(KST).strftime("%Y%m%d")

        # Phase 1: KIS 데이터 조회 + 스코어링 (순차 — KIS rate limit, 종목 간 딜레이)
        pre_assessed: list[dict] = []
        filter_stats = {"data_fail": 0, "score_none": 0, "score_low": 0, "pass": 0}
        # 탈락 종목 수집 — scan_log 생성 후 quality_block으로 일괄 기록 (UI 노출용)
        rejected_stocks: list[dict] = []
        for idx, item in enumerate(universe):
            stock_code = item["code"]
            stock_name = item.get("name") or stock_code
            # KIS rate limit 경합 방지: 종목 간 0.5초 딜레이
            if idx > 0:
                await asyncio.sleep(0.5)
            try:
                daily_prices = await kis_stock.get_daily_price(stock_code, period="D")
                if not daily_prices or len(daily_prices) < 20:
                    filter_stats["data_fail"] += 1
                    rejected_stocks.append(
                        {
                            "stock_code": stock_code,
                            "stock_name": stock_name,
                            "reason": "insufficient_daily_history",
                            "detail": f"need=20 got={len(daily_prices) if daily_prices else 0}",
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
                    # 사유를 reason 레이블과 detail에 모두 반영해 UI 필터링이 가능하게 함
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
                        RsiScanCandidate(
                            stock_code=stock_code,
                            corp_name=stock_name,
                            rsi=result.rsi_current,
                            is_new_crossover=result.is_new_crossover,
                            momentum_score=result.momentum_score,
                            performance_3m=result.performance_3m,
                            bb_upper=result.bb_upper,
                            ai_verdict="already_registered",
                            detail=result.detail,
                        )
                    )
                    continue

                pre_assessed.append(
                    {
                        "stock_code": stock_code,
                        "corp_name": stock_name,
                        "result": result,
                        "ai_score": min(100, int(result.momentum_score)),
                        "needs_ai": result.momentum_score >= 60,
                        "stock_verdict": "buy_ok",
                        "ai_reasoning": result.detail,
                    }
                )
            except Exception as e:
                logger.error(
                    "RSI 모멘텀 스캔 개별 실패",
                    strategy="swing_rsi_momentum",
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
            "RSI 모멘텀 스캔 필터 결과",
            strategy="swing_rsi_momentum",
            universe_size=len(universe),
            data_fail=filter_stats["data_fail"],
            score_none=filter_stats["score_none"],
            score_low=filter_stats["score_low"],
            passed=filter_stats["pass"],
        )

        # Phase 2: AI 판단 병렬 처리 (momentum_score >= 60 대상만)
        ai_items = [p for p in pre_assessed if p["needs_ai"]]
        if ai_items:
            from app.common.logging.ai_decision_logger import save_ai_decision
            from app.worker.trading.ai_advisor.config import create_ai_advisor

            vkospi = await self._get_vkospi(kis_stock)
            sem = asyncio.Semaphore(5)

            async def _assess(p):
                async with sem:
                    advisor = create_ai_advisor(strategy_type="swing_rsi_momentum")
                    return await advisor.safe_assess_rsi_momentum(
                        stock_code=p["stock_code"],
                        corp_name=p["corp_name"],
                        rsi=p["result"].rsi_current,
                        momentum_score=p["result"].momentum_score,
                        vkospi=vkospi,
                    )

            assessments = await asyncio.gather(*[_assess(p) for p in ai_items], return_exceptions=True)

            for p, assessment in zip(ai_items, assessments):
                if isinstance(assessment, BaseException):
                    logger.warning(
                        "RSI 모멘텀 AI 평가 실패",
                        strategy="swing_rsi_momentum",
                        stock_code=p["stock_code"],
                        error=str(assessment),
                    )
                    continue
                p["stock_verdict"] = assessment.stock_verdict
                self._market_regime = assessment.market_regime
                p["ai_reasoning"] = (
                    f"{p['result'].detail} | AI={assessment.stock_verdict}({assessment.stock_reason[:60]})"
                )
                decision = "hold" if assessment.stock_verdict == "skip" else "buy"
                await save_ai_decision(
                    self._db,
                    stock_code=p["stock_code"],
                    decision=decision,
                    confidence=assessment.confidence,
                    reasoning=assessment.stock_reason,
                    strategy_type="swing_rsi_momentum",
                    trading_mode=self._trading_mode,
                    indicators={
                        "rsi": p["result"].rsi_current,
                        "momentum_score": p["result"].momentum_score,
                        "market_regime": assessment.market_regime,
                    },
                    provider="gemini",
                    model="gemini-2.5-flash",
                )

        # Phase 3: Disclosure/후보 생성 (순차)
        for p in pre_assessed:
            if p["stock_verdict"] == "skip":
                logger.info("RSI 모멘텀 AI 차단", strategy="swing_rsi_momentum", stock_code=p["stock_code"])
                continue

            result = p["result"]
            bb_info = f"BB상단={result.bb_upper:,.0f}" if result.bb_upper else ""
            cross_tag = "[신규크로스]" if result.is_new_crossover else "[지속]"
            report_nm = f"[RSI모멘텀{cross_tag}] RSI={result.rsi_current:.1f} {bb_info}"

            self._db.add(
                Disclosure(
                    strategy_config_id=strategy_config_id,
                    stock_code=p["stock_code"],
                    corp_name=p["corp_name"],
                    corp_cls="Y",
                    report_nm=report_nm[:80],
                    rcept_no=f"rsi_momentum_{p['stock_code']}_{today_str}",
                    rcept_dt=today_str,
                    ai_score=p["ai_score"],
                    ai_sentiment="positive",
                    ai_reasoning=p["ai_reasoning"][:500],
                    event_type="other",
                    entry_score=p["ai_score"],
                    scan_price=p["result"].current_price,
                    is_actionable=True,
                    trading_mode=self._trading_mode,
                )
            )
            candidates.append(
                RsiScanCandidate(
                    stock_code=p["stock_code"],
                    corp_name=p["corp_name"],
                    rsi=result.rsi_current,
                    is_new_crossover=result.is_new_crossover,
                    momentum_score=result.momentum_score,
                    performance_3m=result.performance_3m,
                    bb_upper=result.bb_upper,
                    ai_verdict=p["stock_verdict"],
                    detail=p["ai_reasoning"],
                )
            )
            logger.info(
                "RSI 모멘텀 매수 후보",
                strategy="swing_rsi_momentum",
                stock_code=p["stock_code"],
                corp_name=p["corp_name"],
                rsi=result.rsi_current,
                score=result.momentum_score,
                perf_3m=f"{result.performance_3m:+.1%}",
            )

        await self._db.commit()

        new_candidates = [c for c in candidates if c.ai_verdict != "already_registered"]
        if new_candidates:
            msg = f"📉🔄 RSI 모멘텀 매수 후보 {len(new_candidates)}건\n"
            msg += f"시장레짐: {self._market_regime}\n\n"
            for c in new_candidates:
                msg += (
                    f"• {c.corp_name}({c.stock_code})\n"
                    f"  RSI={c.rsi:.1f}({'신규' if c.is_new_crossover else '지속'}) "
                    f"3M={c.performance_3m:+.1%} 점수={c.momentum_score:.0f}\n"
                )
            await send_telegram(msg)

        logger.info("RSI 모멘텀 스캔 완료", strategy="swing_rsi_momentum", candidates=len(candidates))
        new_candidates = [c for c in candidates if c.ai_verdict != "already_registered"]
        rsi_passed_count = filter_stats["pass"]  # RSI 스코어링 통과 (AI 이전)
        from app.common.logging.scan_logger import record_scan

        scan_log = await record_scan(
            self._db,
            "swing_rsi_momentum",
            total_checked=len(universe),
            candidates_found=rsi_passed_count,
            filter_passed=len(candidates),
            candidates_passed=len(new_candidates),
            message=f"{len(universe)}종목 스캔 → {len(new_candidates)}건 후보",
            strategy_config_id=strategy_config_id,
            trading_mode=self._trading_mode,
        )

        from uuid import uuid4

        from app.common.logging.scan_detail_logger import record_scan_detail

        # ── 탈락 종목 quality_block 기록 (UI '탈락' 탭에서 확인 가능) ──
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
                strategy_type="swing_rsi_momentum",
                pipeline_id=str(uuid4()),
            )

        # ── candidate phase 기록 (RSI 통과 = 후보 선정) ──
        candidate_pipe_ids: dict[str, str] = {}
        # already_registered 항목 (RSI 통과했으나 이미 등록됨)
        already_registered = [c for c in candidates if c.ai_verdict == "already_registered"]
        for c in already_registered:
            pipe_id = str(uuid4())
            candidate_pipe_ids[c.stock_code] = pipe_id
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.corp_name,
                phase="candidate",
                score=c.momentum_score,
                detail=f"RSI={c.rsi:.1f} score={c.momentum_score:.0f}",
                trading_mode=self._trading_mode,
                strategy_type="swing_rsi_momentum",
                pipeline_id=pipe_id,
            )
        # pre_assessed 항목 (RSI 통과 → AI 평가 대상)
        for p in pre_assessed:
            pipe_id = str(uuid4())
            candidate_pipe_ids[p["stock_code"]] = pipe_id
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=p["stock_code"],
                stock_name=p["corp_name"],
                phase="candidate",
                score=p["result"].momentum_score,
                detail=f"RSI={p['result'].rsi_current:.1f} score={p['result'].momentum_score:.0f}",
                trading_mode=self._trading_mode,
                strategy_type="swing_rsi_momentum",
                pipeline_id=pipe_id,
            )

        # ── ai_pass / ai_block phase 기록 ──
        self._pipeline_ids: dict[str, str] = {}
        for c in candidates:
            pipe_id = candidate_pipe_ids.get(c.stock_code, str(uuid4()))
            if c.ai_verdict not in ("already_registered", "skip"):
                self._pipeline_ids[c.stock_code] = pipe_id
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.corp_name,
                phase="ai_pass" if c.ai_verdict not in ("already_registered", "skip") else "ai_block",
                score=c.momentum_score,
                detail=c.detail[:200],
                trading_mode=self._trading_mode,
                strategy_type="swing_rsi_momentum",
                pipeline_id=pipe_id,
            )
        await self._db.commit()

        return candidates
