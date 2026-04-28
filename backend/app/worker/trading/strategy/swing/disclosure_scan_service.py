"""공시 기반 스윙 스캔 서비스 — SwingEngine과 API 엔드포인트에서 공유"""

import asyncio
from dataclasses import dataclass

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from app.domains.disclosure.score_utils import normalize_score_100, normalize_threshold_100
from app.external.kis.domestic_stock import KisDomesticStock
from app.worker.trading.strategy.swing.analyzer import SwingAnalyzer
from app.worker.trading.strategy.swing.collector import SwingDisclosureCollector

logger = structlog.get_logger()


# 공시 종류별 점수 가산 — 학술 이벤트 스터디에서 효과가 강하게 확인되는 유형은 가산,
# 모호한 'other'는 감점. 흑자전환·자기주식소각 키워드는 추가 보너스.
_EVENT_TYPE_BONUS: dict[str, int] = {
    "earnings": 5,  # 잠정실적·매출액 구조 — 흑자전환 D+5 +3~7%
    "buyback": 5,  # 자기주식 취득 — 5거래일 평균 +1.5~3.0% CAR
    "approval": 3,  # 승인·인허가
    "contract": 0,  # 단일판매계약 — 매출 비중에 따라 변동 큼, AI 점수에 위임
    "other": -5,  # 모호 공시는 감점
}


def _event_type_bonus(event_type: str | None, report_nm: str) -> int:
    """공시 종류별 점수 가산. 강한 키워드(흑자전환/자기주식소각)는 추가 보너스."""
    bonus = _EVENT_TYPE_BONUS.get(event_type or "", 0)
    if "흑자전환" in report_nm:
        bonus += 5
    if "자기주식소각" in report_nm:
        bonus += 3
    return bonus


# Pump-Dump 차단 임계값 — 시총 작은 종목이 공시일에 이미 큰 폭 상승했다면
# insider 흐름 가능성 높아 D+1 진입은 위험. 학술적으로 small-cap+pre-event spike는
# CAR 평균 음수 또는 noise 많음.
_PUMP_DUMP_MARKET_CAP_OKU = 1000  # 1000억원 (KIS hts_avls 단위 = 억원)
_PUMP_DUMP_CHANGE_RATE_PCT = 5.0  # 공시일 종가 기준 +5% 이상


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

    def __init__(
        self,
        db: AsyncSession,
        strategy_config: dict,
        trading_mode: str = "mock",
        kis_stock: KisDomesticStock | None = None,
    ) -> None:
        self._db = db
        self._cfg = strategy_config
        self._trading_mode = trading_mode
        self._kis_stock = kis_stock  # pump-dump 필터에서 사용. 미주입 시 차단 skip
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
            # 공시 종류별 차등 가산점 (학술 이벤트 스터디 효과 반영)
            bonus = _event_type_bonus(result.event_type, d.report_nm)
            adjusted_score = max(0, min(100, (normalized_score or 0) + bonus))
            d.ai_score = adjusted_score
            d.ai_sentiment = result.sentiment
            d.ai_reasoning = result.reasoning
            d.event_type = result.event_type
            d.risk_flags = _json.dumps(result.risk_flags) if result.risk_flags else None
            d.entry_score = adjusted_score
            d.is_actionable = adjusted_score >= min_score and not result.risk_flags

            # pump-dump 차단: 시총≤1000억 + 공시일 +5% 이상은 insider 흐름 의심
            if d.is_actionable and await self._is_pump_dump_risk(d.stock_code):
                d.is_actionable = False
                d.exclude_reason = "pump_dump_risk"
                logger.info(
                    "pump-dump 위험 차단",
                    strategy="swing",
                    stock_code=d.stock_code,
                    corp_name=d.corp_name,
                )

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
                    ai_score=int(adjusted_score),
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
                    score=adjusted_score,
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
            message=f"{len(new_disclosures)}종목 스캔 → {len(actionable)}건 후보",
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

    async def _is_pump_dump_risk(self, stock_code: str) -> bool:
        """시총 ≤1000억 + 공시일 종가 +5% 이상 → pump-dump 의심.

        KIS get_price 호출 실패 시 False (안전한 차단 미적용).
        """
        if self._kis_stock is None:
            return False
        try:
            price = await self._kis_stock.get_price(stock_code)
            return (
                0 < price.market_cap_oku < _PUMP_DUMP_MARKET_CAP_OKU and price.change_rate >= _PUMP_DUMP_CHANGE_RATE_PCT
            )
        except Exception as e:
            logger.warning("pump-dump 위험 판정 실패 (차단 안 함)", stock_code=stock_code, error=str(e))
            return False
