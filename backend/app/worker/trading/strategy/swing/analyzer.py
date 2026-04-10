"""AI 기반 공시 분석 — 룰 기반 1차 추출 + AI 검증 + 수치 merge 파이프라인"""

import structlog

from app.domains.disclosure.models import Disclosure
from app.external.dart.client import DartClient
from app.external.dart.extractor import QuantHints, extract_quant_hints
from app.worker.trading.ai_advisor.base import AiAdvisorBase, SwingScoreResult
from app.worker.trading.ai_advisor.config import create_ai_advisor

logger = structlog.get_logger()


def _merge_quant(result: SwingScoreResult, hints: QuantHints) -> SwingScoreResult:
    """룰 기반 추출값을 AI 응답에 병합 — 파서 추출값이 1순위 truth.

    우선순위:
    - yoy_growth: 흑자전환 → 2.0 강제, 그 외 hints.yoy_pct → AI 추정 순
    - buyback_ratio: hints.buyback_pct → AI 추정 순 (시총 비율 직접 명시)
    - contract_ratio: hints.contract_ratio_pct → AI 추정 순 (매출 대비 직접 명시)
    - contract_amounts만 있는 경우: 연매출 데이터 없어 비율 계산 불가 → AI 추정 유지
    """
    overrides: dict[str, object] = {}

    # yoy_growth
    if hints.is_turnaround:
        if result.yoy_growth != 2.0:
            overrides["yoy_growth"] = 2.0
        result.yoy_growth = 2.0
    elif hints.yoy_pct is not None:
        rule_val = hints.yoy_pct / 100.0
        if result.yoy_growth is None or abs(result.yoy_growth - rule_val) > 0.05:
            overrides["yoy_growth"] = rule_val
        result.yoy_growth = rule_val

    # buyback_ratio
    if hints.buyback_pct is not None:
        rule_val = hints.buyback_pct / 100.0
        if result.buyback_ratio is None or abs(result.buyback_ratio - rule_val) > 0.005:
            overrides["buyback_ratio"] = rule_val
        result.buyback_ratio = rule_val

    # contract_ratio — 본문에 매출 대비 비율 직접 명시된 경우만 override
    if hints.contract_ratio_pct is not None:
        rule_val = hints.contract_ratio_pct / 100.0
        if result.contract_ratio is None or abs(result.contract_ratio - rule_val) > 0.01:
            overrides["contract_ratio"] = rule_val
        result.contract_ratio = rule_val

    if overrides:
        logger.info(
            "정량 수치 파서→결과 override",
            strategy="swing",
            overrides={k: round(float(v), 4) for k, v in overrides.items()},  # type: ignore[arg-type]
            hints=hints.raw_hits,
        )

    return result


class SwingAnalyzer:
    """공시 기반 스윙 매수 후보 분석 — 룰 기반 추출 → AI 검증 → merge"""

    def __init__(self, ai: AiAdvisorBase | None = None) -> None:
        self._ai = ai or create_ai_advisor(strategy_type="swing")
        self._dart = DartClient()

    async def analyze(self, disclosure: Disclosure) -> SwingScoreResult:
        """공시 분석 3단계:
        1. 룰 기반 정량 수치 1차 추출
        2. AI에게 본문 + 사전 추출값 전달 (AI는 검증·보완·점수화)
        3. 파서 추출값으로 AI 응답 merge (파서가 1순위 truth)
        """
        # 1단계: 공시 본문 원문 추출
        body_text = await self._dart.get_disclosure_summary(
            disclosure.rcept_no,
            disclosure.report_nm,
            disclosure.rcept_dt,
        )

        # 2단계: 룰 기반 정량 수치 1차 추출
        quant_hints = extract_quant_hints(body_text) if body_text else QuantHints()
        if quant_hints.has_any:
            logger.info(
                "정량 수치 사전 추출",
                strategy="swing",
                rcept_no=disclosure.rcept_no,
                hits=quant_hints.raw_hits,
            )

        # 3단계: AI에게 본문 + 사전 추출값 함께 전달
        hint_section = quant_hints.to_prompt_section()
        body_summary = f"{hint_section}\n\n{body_text}".strip() if body_text else hint_section

        result = await self._ai.safe_score_disclosure(
            stock_code=disclosure.stock_code,
            corp_name=disclosure.corp_name,
            report_nm=disclosure.report_nm,
            corp_cls=disclosure.corp_cls,
            rcept_dt=disclosure.rcept_dt,
            body_summary=body_summary,
        )

        # 4단계: 파서 추출값으로 AI 응답 merge (파서 1순위)
        return _merge_quant(result, quant_hints)
