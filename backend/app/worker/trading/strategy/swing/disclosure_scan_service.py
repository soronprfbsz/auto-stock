"""공시 기반 스윙 스캔 서비스 — SwingEngine과 API 엔드포인트에서 공유"""

import asyncio
from dataclasses import dataclass

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.disclosure.score_utils import normalize_score_100, normalize_threshold_100
from app.worker.trading.strategy.swing.analyzer import SwingAnalyzer
from app.worker.trading.strategy.swing.collector import SwingDisclosureCollector

logger = structlog.get_logger()


@dataclass
class DisclosureScanCandidate:
    stock_code: str
    corp_name: str
    report_nm: str
    ai_score: int
    event_type: str
    sentiment: str
    reasoning: str
    is_actionable: bool


class DisclosureScanService:
    """공시 기반 스윙 스캔 — 공시 수집 → AI 분석 → 후보 선정"""

    def __init__(self, db: AsyncSession, strategy_config: dict, trading_mode: str = "mock") -> None:
        self._db = db
        self._cfg = strategy_config
        self._trading_mode = trading_mode
        self._collector = SwingDisclosureCollector(db, trading_mode=trading_mode)

        custom_prompt = strategy_config.get("ai_prompt")
        if custom_prompt:
            from app.worker.trading.ai_advisor.config import create_ai_advisor

            ai = create_ai_advisor(strategy_type="swing", custom_prompt=custom_prompt)
            self._analyzer = SwingAnalyzer(ai=ai)
        else:
            self._analyzer = SwingAnalyzer()

    async def run(self) -> list[DisclosureScanCandidate]:
        """스캔 실행 — DART 공시 수집 + AI 분석 + 후보 선정"""
        import json as _json

        logger.info("공시 스캔 시작 (수동/자동)", strategy="swing")
        new_disclosures = await self._collector.collect_today()
        if not new_disclosures:
            logger.info("오늘 신규 공시 없음", strategy="swing")
            from app.common.logging.scan_logger import record_scan

            await record_scan(
                self._db,
                "swing",
                status="no_data",
                message="오늘 신규 공시 없음",
                trading_mode=self._trading_mode,
            )
            return []

        positive = [
            d
            for d in new_disclosures
            if not d.exclude_reason and SwingDisclosureCollector.is_positive_disclosure(d.report_nm)
        ]
        logger.info("긍정 공시 필터링", strategy="swing", total=len(new_disclosures), positive=len(positive))
        if not positive:
            from app.common.logging.scan_logger import record_scan

            await record_scan(
                self._db,
                "swing",
                total_checked=len(new_disclosures),
                message=f"{len(new_disclosures)}건 수집, 긍정 공시 없음",
                trading_mode=self._trading_mode,
            )
            return []

        min_score = normalize_threshold_100(self._cfg.get("min_ai_score", 18), default=50.0)
        candidates: list[DisclosureScanCandidate] = []

        # AI 분석 — 병렬 처리
        from app.common.logging.ai_decision_logger import save_ai_decision

        sem = asyncio.Semaphore(5)

        async def _analyze(d):
            async with sem:
                return await self._analyzer.analyze(d)

        analyses = await asyncio.gather(*[_analyze(d) for d in positive], return_exceptions=True)

        for d, result in zip(positive, analyses):
            if isinstance(result, BaseException):
                logger.warning("스윙 AI 분석 실패", stock_code=d.stock_code, error=str(result))
                continue
            normalized_score = normalize_score_100(result.final_score)
            d.ai_score = normalized_score
            d.ai_sentiment = result.sentiment
            d.ai_reasoning = result.reasoning
            d.event_type = result.event_type
            d.risk_flags = _json.dumps(result.risk_flags) if result.risk_flags else None
            d.entry_score = normalized_score
            d.is_actionable = (normalized_score or 0) >= min_score and not result.risk_flags

            decision = "buy" if d.is_actionable else "hold"
            try:
                await save_ai_decision(
                    self._db,
                    stock_code=d.stock_code,
                    decision=decision,
                    confidence=min(1.0, result.final_score / 30),
                    reasoning=result.reasoning[:500],
                    strategy_type="swing",
                    trading_mode=self._trading_mode,
                    indicators={"event_type": result.event_type, "score": result.final_score},
                    provider="gemini",
                    model="gemini-2.5-flash",
                )
            except Exception:
                pass  # ai_decision 저장 실패해도 스캔은 계속

            candidates.append(
                DisclosureScanCandidate(
                    stock_code=d.stock_code,
                    corp_name=d.corp_name,
                    report_nm=d.report_nm,
                    ai_score=int(normalized_score or 0),
                    event_type=result.event_type,
                    sentiment=result.sentiment,
                    reasoning=result.reasoning[:300],
                    is_actionable=d.is_actionable,
                )
            )

            if d.is_actionable:
                logger.info(
                    "스윙 매수 후보",
                    strategy="swing",
                    stock_code=d.stock_code,
                    corp_name=d.corp_name,
                    score=normalized_score,
                    event_type=d.event_type,
                )

        await self._db.commit()

        from app.common.notification.telegram import send_telegram

        actionable = [c for c in candidates if c.is_actionable]
        if actionable:
            msg = f"📋 스윙 매수 후보 {len(actionable)}건\n\n"
            for c in actionable:
                msg += (
                    f"• {c.corp_name}({c.stock_code})\n"
                    f"  {c.report_nm[:35]}\n"
                    f"  점수: {c.ai_score}/100 | 유형: {c.event_type}\n"
                )
            await send_telegram(msg)

        logger.info("공시 스캔 완료", strategy="swing", total=len(candidates), actionable=len(actionable))
        from app.common.logging.scan_logger import record_scan

        scan_log = await record_scan(
            self._db,
            "swing",
            total_checked=len(new_disclosures),
            candidates_found=len(positive),
            filter_passed=len(actionable),
            candidates_passed=len(actionable),
            message=f"{len(new_disclosures)}건 수집 → {len(positive)}건 긍정 공시 → {len(candidates)}건 AI 분석 → {len(actionable)}건 매수 후보",
            trading_mode=self._trading_mode,
        )

        from uuid import uuid4

        from app.common.logging.scan_detail_logger import record_scan_detail

        # ── candidate phase 기록 (긍정 공시 = 후보 선정) ──
        candidate_pipe_ids: dict[str, str] = {}
        for disc in positive:
            pipe_id = str(uuid4())
            candidate_pipe_ids[disc.stock_code] = pipe_id
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=disc.stock_code,
                stock_name=disc.corp_name,
                phase="candidate",
                detail=disc.report_nm[:200],
                trading_mode=self._trading_mode,
                strategy_type="swing",
                pipeline_id=pipe_id,
            )

        # ── ai_pass / ai_block phase 기록 ──
        self._pipeline_ids: dict[str, str] = {}
        for c in candidates:
            pipe_id = candidate_pipe_ids.get(c.stock_code, str(uuid4()))
            if c.is_actionable:
                self._pipeline_ids[c.stock_code] = pipe_id
            await record_scan_detail(
                self._db,
                scan_log_id=scan_log.id,
                stock_code=c.stock_code,
                stock_name=c.corp_name,
                phase="ai_pass" if c.is_actionable else "ai_block",
                score=c.ai_score,
                detail=c.report_nm[:200],
                trading_mode=self._trading_mode,
                strategy_type="swing",
                pipeline_id=pipe_id,
            )
        await self._db.commit()

        return candidates
