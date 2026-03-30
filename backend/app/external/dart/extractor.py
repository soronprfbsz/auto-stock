"""DART 공시 본문 정량 수치 1차 추출 (룰 기반)

AI 분석 전 단계에서 정규식으로 핵심 수치를 뽑아
AI 프롬프트에 '참고용 사전 추출값'으로 제공합니다.
AI는 이 수치를 검증·보완하는 역할을 합니다.
"""

import re
from dataclasses import dataclass, field


@dataclass
class QuantHints:
    """룰 기반으로 추출한 정량 힌트"""
    contract_amounts: list[float] = field(default_factory=list)  # 억 단위 계약/공급금액들
    contract_ratio_pct: float | None = None   # "매출액의 X.X%" 직접 명시된 경우
    yoy_pct: float | None = None              # YoY 증감률 (%)
    is_turnaround: bool = False               # 흑자전환 키워드 발견
    buyback_amount: float | None = None       # 자사주 취득예정금액 (억)
    buyback_pct: float | None = None          # 자사주 시가총액 대비 비율 (%)
    raw_hits: list[str] = field(default_factory=list)  # 매칭된 원문 조각 (검증용)

    @property
    def has_any(self) -> bool:
        return bool(
            self.contract_amounts or self.contract_ratio_pct is not None
            or self.yoy_pct is not None or self.is_turnaround
            or self.buyback_amount is not None or self.buyback_pct is not None
        )

    def to_prompt_section(self) -> str:
        """AI 프롬프트에 삽입할 '사전 추출값' 섹션 반환"""
        if not self.has_any:
            return ""
        lines = ["## 사전 추출 수치 (룰 기반, 참고용 — AI가 본문 기준으로 검증·수정해주세요)"]
        if self.contract_amounts:
            amounts_str = ", ".join(f"{a:,.0f}억" for a in self.contract_amounts)
            lines.append(f"- 계약/수주금액: {amounts_str}")
        if self.contract_ratio_pct is not None:
            lines.append(f"- 연매출 대비 비율: 약 {self.contract_ratio_pct:.1f}% (본문 명시)")
        if self.is_turnaround:
            lines.append("- 흑자전환 키워드 발견 (yoy_growth=2.0 규약 적용 권장)")
        elif self.yoy_pct is not None:
            sign = "+" if self.yoy_pct >= 0 else ""
            lines.append(f"- YoY 영업이익 증감: {sign}{self.yoy_pct:.1f}%")
        if self.buyback_amount is not None:
            lines.append(f"- 자사주 취득예정금액: {self.buyback_amount:,.0f}억")
        if self.buyback_pct is not None:
            lines.append(f"- 시가총액 대비: {self.buyback_pct:.2f}%")
        return "\n".join(lines)


# ── 정규식 패턴 ───────────────────────────────────────────

# 계약/공급/수주 금액: "계약금액 500억", "공급금액 1,234억원", "수주금액 800억원"
_CONTRACT_AMT = re.compile(
    r"(?:계약금액|공급금액|수주금액|납품금액|공급계약금액)[^\d]{0,10}([\d,]+)\s*억",
    re.IGNORECASE,
)

# 매출액 대비 비율: "매출액의 12.3%", "연매출액 대비 8.5%"
_CONTRACT_RATIO = re.compile(
    r"(?:매출액|연매출)(?:의|대비)[^\d]{0,10}([\d.]+)\s*%",
    re.IGNORECASE,
)

# YoY 증감률: "전년 동기 대비 +35.2%", "전년비 -12%", "YoY +25.0%"
_YOY_PCT = re.compile(
    r"(?:전년\s*동기\s*대비|전년비|YoY)[^\d\-+]{0,10}([+\-−]?\s*[\d.]+)\s*%",
    re.IGNORECASE,
)

# 흑자전환 키워드
_TURNAROUND = re.compile(r"흑자\s*전환|적자\s*탈출|영업이익\s*흑자")

# 자사주 취득예정금액
_BUYBACK_AMT = re.compile(
    r"(?:취득예정금액|취득금액|매입금액)[^\d]{0,10}([\d,]+)\s*억",
    re.IGNORECASE,
)

# 자사주 시가총액 대비 비율: "시가총액의 3.5%", "시총 대비 2.1%"
_BUYBACK_PCT = re.compile(
    r"(?:시가총액|시총)(?:의|대비|의\s*약)[^\d]{0,10}([\d.]+)\s*%",
    re.IGNORECASE,
)


def _parse_amount(s: str) -> float:
    return float(s.replace(",", ""))


def _parse_pct(s: str) -> float:
    return float(s.replace(" ", "").replace("−", "-").replace(",", ""))


def extract_quant_hints(text: str) -> QuantHints:
    """DART 공시 텍스트에서 정량 수치를 1차 추출합니다."""
    hints = QuantHints()

    for m in _CONTRACT_AMT.finditer(text):
        try:
            hints.contract_amounts.append(_parse_amount(m.group(1)))
            hints.raw_hits.append(m.group(0)[:50])
        except ValueError:
            pass

    m = _CONTRACT_RATIO.search(text)
    if m:
        try:
            hints.contract_ratio_pct = _parse_pct(m.group(1))
            hints.raw_hits.append(m.group(0)[:50])
        except ValueError:
            pass

    if _TURNAROUND.search(text):
        hints.is_turnaround = True
        hints.raw_hits.append("흑자전환")
    else:
        m = _YOY_PCT.search(text)
        if m:
            try:
                hints.yoy_pct = _parse_pct(m.group(1))
                hints.raw_hits.append(m.group(0)[:50])
            except ValueError:
                pass

    m = _BUYBACK_AMT.search(text)
    if m:
        try:
            hints.buyback_amount = _parse_amount(m.group(1))
            hints.raw_hits.append(m.group(0)[:50])
        except ValueError:
            pass

    m = _BUYBACK_PCT.search(text)
    if m:
        try:
            hints.buyback_pct = _parse_pct(m.group(1))
            hints.raw_hits.append(m.group(0)[:50])
        except ValueError:
            pass

    return hints
