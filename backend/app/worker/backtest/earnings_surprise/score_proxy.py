"""프록시 스코어링 — AI 없이 QuantHints + 룰로 빠른 엣지 탐색

최종 점수 (0~100):
- event_type 기본 점수
- YoY 성장률 보너스
- 흑자전환 보너스
- 계약금액/연매출 비율 보너스
- 자사주 비율 보너스
"""

from __future__ import annotations

import pandas as pd
import structlog

from app.external.dart.extractor import QuantHints, extract_quant_hints

logger = structlog.get_logger()


EVENT_TYPE_BASE_SCORE = {
    "earnings_preliminary": 55,  # 잠정실적 (우선순위 높음)
    "earnings_report": 50,  # 분기/반기/사업보고서
    "contract": 45,  # 수주/공급계약
    "buyback": 40,  # 자사주 취득/소각
    "approval": 35,  # 승인/인허가
    "other": 20,
}


def _infer_event_type(report_nm: str) -> str:
    """공시 제목에서 event_type 추론"""
    # 잠정실적 (우선순위: 분기보고서보다 신호 강함)
    if any(k in report_nm for k in ["잠정", "영업(잠정)", "매출액또는손익구조"]):
        return "earnings_preliminary"
    # 정기공시 (분기/반기/사업보고서)
    if any(k in report_nm for k in ["분기보고서", "반기보고서", "사업보고서"]):
        return "earnings_report"
    if any(k in report_nm for k in ["수주", "공급계약", "납품계약", "신규계약", "계약체결"]):
        return "contract"
    if "자기주식" in report_nm:
        return "buyback"
    if any(k in report_nm for k in ["양산", "승인", "인허가", "허가", "FDA", "특허"]):
        return "approval"
    return "other"


def _calc_quant_bonus(hints: QuantHints, event_type: str) -> int:
    """정량 지표 보너스 (0~50)"""
    bonus = 0

    # YoY 성장 (실적 이벤트 주요 시그널)
    if hints.is_turnaround:
        bonus += 25  # 흑자전환은 매우 강한 시그널
    elif hints.yoy_pct is not None:
        if hints.yoy_pct >= 50:
            bonus += 25
        elif hints.yoy_pct >= 30:
            bonus += 18
        elif hints.yoy_pct >= 15:
            bonus += 10
        elif hints.yoy_pct >= 0:
            bonus += 3

    # 계약 규모 (계약 이벤트 주요 시그널)
    if hints.contract_ratio_pct is not None:
        if hints.contract_ratio_pct >= 20:
            bonus += 20
        elif hints.contract_ratio_pct >= 10:
            bonus += 12
        elif hints.contract_ratio_pct >= 5:
            bonus += 6

    # 자사주 규모 (buyback 이벤트 주요 시그널)
    if hints.buyback_pct is not None:
        if hints.buyback_pct >= 3.0:
            bonus += 15
        elif hints.buyback_pct >= 1.0:
            bonus += 8
        elif hints.buyback_pct >= 0.5:
            bonus += 3

    return min(50, bonus)


def calculate_proxy_score(report_nm: str | float, body_text: str | float | None) -> dict:  # type: ignore[type-arg]
    """프록시 스코어 계산

    Returns:
        dict with keys:
        - event_type: str
        - proxy_score: 0~100
        - yoy_pct: float | None
        - is_turnaround: bool
        - contract_ratio_pct: float | None
        - buyback_pct: float | None
        - base_score: int
        - quant_bonus: int
    """
    # NaN/None → 빈 문자열
    report_nm_str = str(report_nm) if report_nm and not pd.isna(report_nm) else ""
    body_str = str(body_text) if body_text and not pd.isna(body_text) else ""
    event_type = _infer_event_type(report_nm_str)
    base = EVENT_TYPE_BASE_SCORE.get(event_type, 20)
    hints = extract_quant_hints(body_str)
    quant_bonus = _calc_quant_bonus(hints, event_type)
    score = min(100, base + quant_bonus)

    return {
        "event_type": event_type,
        "proxy_score": score,
        "base_score": base,
        "quant_bonus": quant_bonus,
        "yoy_pct": hints.yoy_pct,
        "is_turnaround": hints.is_turnaround,
        "contract_ratio_pct": hints.contract_ratio_pct,
        "buyback_pct": hints.buyback_pct,
    }


def score_disclosures_df(disclosures_df: pd.DataFrame) -> pd.DataFrame:
    """공시 DataFrame에 프록시 점수 컬럼 추가

    Required columns: report_nm, body_text
    Adds: event_type, proxy_score, yoy_pct, is_turnaround, contract_ratio_pct, buyback_pct, base_score, quant_bonus
    """
    if "body_text" not in disclosures_df.columns:
        raise ValueError("disclosures_df에 'body_text' 컬럼 필요")

    rows = []
    for rec in disclosures_df.to_dict("records"):
        score = calculate_proxy_score(rec["report_nm"], rec.get("body_text", ""))
        rows.append(score)

    score_df = pd.DataFrame(rows)
    result = pd.concat([disclosures_df.reset_index(drop=True), score_df], axis=1)
    logger.info(
        "프록시 스코어 계산 완료",
        total=len(result),
        mean_score=round(float(result["proxy_score"].mean()), 1),
        high_score=int((result["proxy_score"] >= 70).sum()),
    )
    return result
