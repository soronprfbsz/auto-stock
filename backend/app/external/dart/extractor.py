"""DART 공시 본문 정량 수치 1차 추출 (룰 기반)

AI 분석 전 단계에서 정규식으로 핵심 수치를 뽑아
AI 프롬프트에 '참고용 사전 추출값'으로 제공합니다.
AI는 이 수치를 검증·보완하는 역할을 합니다.

지원 단위: 원, 백만원, 천만원, 억원
YoY 표현: 전년동기대비/전기대비/전년도대비/YoY/▲▼△ 화살표 표기
"""

import re
from dataclasses import dataclass, field


@dataclass
class QuantHints:
    """룰 기반으로 추출한 정량 힌트"""
    contract_amounts: list[float] = field(default_factory=list)  # 억 단위 계약/공급금액
    contract_ratio_pct: float | None = None   # 연매출 대비 비율 (%, 본문 직접 명시)
    yoy_pct: float | None = None              # YoY 증감률 (%)
    is_turnaround: bool = False               # 흑자전환 키워드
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
            amounts_str = ", ".join(f"{a:,.1f}억" for a in self.contract_amounts)
            lines.append(f"- 계약/수주금액: {amounts_str}")
        if self.contract_ratio_pct is not None:
            lines.append(f"- 연매출 대비 비율: 약 {self.contract_ratio_pct:.1f}% (본문 명시)")
        if self.is_turnaround:
            lines.append("- 흑자전환 키워드 발견 (yoy_growth=2.0 규약 적용 권장)")
        elif self.yoy_pct is not None:
            sign = "+" if self.yoy_pct >= 0 else ""
            lines.append(f"- YoY 영업이익 증감: {sign}{self.yoy_pct:.1f}%")
        if self.buyback_amount is not None:
            lines.append(f"- 자사주 취득예정금액: {self.buyback_amount:,.1f}억")
        if self.buyback_pct is not None:
            lines.append(f"- 시가총액 대비: {self.buyback_pct:.2f}%")
        return "\n".join(lines)


# ── 금액 단위 정규화 ──────────────────────────────────────

def _to_eok(digits: str, unit: str) -> float:
    """금액 문자열을 억 단위 float으로 정규화

    단위 키워드(억/백만/천만/만/원)를 기준으로 변환:
    - 억, 억원 → 그대로
    - 백만원, 백만 → /100
    - 천만원, 천만 → /10
    - 만원, 만 → /10000
    - 원 (단위) → /100000000
    """
    val = float(digits.replace(",", ""))
    unit = unit.replace(" ", "")
    if "억" in unit:
        return val
    if "천만" in unit:
        return val / 10
    if "백만" in unit:
        return val / 100
    if "만" in unit:
        return val / 10_000
    if "원" in unit:
        return val / 100_000_000
    return val


# ── 정규식 패턴 ───────────────────────────────────────────

# 금액 단위 그룹 (억/백만원/천만원/만원/원)
_UNIT = r"(억원?|천만원?|백만원?|만원?|원)"

# 계약/수주/공급금액 — 키워드 뒤 금액
# 예: "계약금액 500억원", "공급계약금액 1,234백만원", "신규수주 금액 80,000,000원"
_CONTRACT_AMT = re.compile(
    r"(?:계약금액|공급금액|수주금액|납품금액|공급계약금액|총\s*계약금액"
    r"|계약\s*체결\s*금액|신규\s*수주\s*금액|수주\s*계약\s*금액|계약\s*규모)"
    r"[^\d]{0,15}([\d,]+)\s*" + _UNIT,
    re.IGNORECASE,
)

# 잠정실적 영업이익/당기순이익 금액 (표 스타일 포함)
# 예: "영업이익(손실) 230,000백만원", "당기순이익 45억원"
_EARNINGS_AMT = re.compile(
    r"(?:영업이익(?:\(손실\))?|당기순이익(?:\(손실\))?)[^\d]{0,15}([\d,]+)\s*" + _UNIT,
    re.IGNORECASE,
)

# 연매출 대비 비율 (직접 명시): "매출액의 12.3%", "연매출액 대비 8.5%"
_CONTRACT_RATIO = re.compile(
    r"(?:매출액|연매출(?:액)?)(?:의|대비|의\s*약)[^\d]{0,10}([\d.]+)\s*%",
    re.IGNORECASE,
)

# 흑자전환 키워드
_TURNAROUND = re.compile(
    r"흑자\s*전환|적자\s*탈출|영업이익\s*흑자|적자에서\s*흑자|손실에서\s*이익"
)

# YoY 패턴 (전년 먼저 → 숫자 나중): "전년 동기 대비 +35.2%", "전기 대비 12%"
# 또는 항목 먼저 → YoY 나중: "영업이익 전년 대비 35%", "매출액 전기 대비 12.3%"
_YOY_PREFIX = re.compile(
    r"(?:(?:영업이익|당기순이익|매출액|순이익)[^\d]{0,20})?"
    r"(?:전년\s*동기\s*대비|전년\s*대비|전년도\s*대비|전기\s*대비|직전\s*연도\s*대비|YoY)"
    r"[^\d\-+▲△▼▽]{0,15}([+\-−▲△]?\s*[\d.]+)\s*%",
    re.IGNORECASE,
)

# YoY 패턴 (숫자 먼저 → 증감 나중): "35.2% 증가", "12.3% 감소"
_YOY_SUFFIX = re.compile(
    r"([\d.]+)\s*%\s*(?:증가|성장|감소|하락|줄어|늘어|증감)",
    re.IGNORECASE,
)

# YoY 화살표 패턴 (표 형식): "▲35.2%", "△12%", "▼8.5%"
_YOY_ARROW = re.compile(r"([▲△])\s*([\d.]+)\s*%|([▼▽])\s*([\d.]+)\s*%")

# 자사주 취득예정금액
_BUYBACK_AMT = re.compile(
    r"(?:취득예정금액|취득금액|매입금액|자기주식\s*취득\s*금액)"
    r"[^\d]{0,15}([\d,]+)\s*" + _UNIT,
    re.IGNORECASE,
)

# 자사주 시가총액 대비 비율: "시가총액의 3.5%", "시총 대비 2.1%", "시가총액의 약 3.5%"
_BUYBACK_PCT = re.compile(
    r"(?:시가총액|시총)(?:의\s*약|의|대비)[^\d]{0,10}([\d.]+)\s*%",
    re.IGNORECASE,
)


def _parse_pct(s: str) -> float:
    """퍼센트 문자열 → float (부호 포함)"""
    return float(s.replace(" ", "").replace("−", "-").replace("▲", "").replace("△", "").replace(",", ""))


def extract_quant_hints(text: str) -> QuantHints:
    """DART 공시 텍스트에서 정량 수치를 1차 추출합니다."""
    hints = QuantHints()

    # ── 계약/수주금액 ──────────────────────────────
    for m in _CONTRACT_AMT.finditer(text):
        try:
            eok = _to_eok(m.group(1), m.group(2))
            hints.contract_amounts.append(eok)
            hints.raw_hits.append(m.group(0)[:60])
        except (ValueError, ZeroDivisionError):
            pass

    # 잠정실적 영업이익도 금액으로 참고 (계약금액 없는 경우)
    if not hints.contract_amounts:
        for m in _EARNINGS_AMT.finditer(text):
            try:
                eok = _to_eok(m.group(1), m.group(2))
                hints.contract_amounts.append(eok)
                hints.raw_hits.append(m.group(0)[:60])
            except (ValueError, ZeroDivisionError):
                pass

    # ── 연매출 대비 비율 ───────────────────────────
    m = _CONTRACT_RATIO.search(text)
    if m:
        try:
            hints.contract_ratio_pct = float(m.group(1))
            hints.raw_hits.append(m.group(0)[:60])
        except ValueError:
            pass

    # ── YoY 증감률 ────────────────────────────────
    if _TURNAROUND.search(text):
        hints.is_turnaround = True
        hints.raw_hits.append("흑자전환")
    else:
        yoy: float | None = None

        # 1순위: 전년대비 + 숫자 패턴
        m = _YOY_PREFIX.search(text)
        if m:
            try:
                raw = m.group(1).replace(" ", "").replace("▲", "").replace("△", "")
                yoy = float(raw.replace("−", "-"))
                hints.raw_hits.append(m.group(0)[:60])
            except ValueError:
                pass

        # 2순위: 화살표 패턴 (▲/△/▼/▽)
        if yoy is None:
            for m in _YOY_ARROW.finditer(text):
                try:
                    if m.group(1):  # 상승 화살표
                        yoy = float(m.group(2))
                    else:           # 하락 화살표
                        yoy = -float(m.group(4))
                    hints.raw_hits.append(m.group(0)[:30])
                    break
                except (ValueError, TypeError):
                    pass

        # 3순위: 숫자 + 증가/감소 패턴
        if yoy is None:
            m = _YOY_SUFFIX.search(text)
            if m:
                try:
                    val = float(m.group(1))
                    keyword = m.group(0)
                    if any(k in keyword for k in ("감소", "하락", "줄어")):
                        val = -val
                    yoy = val
                    hints.raw_hits.append(m.group(0)[:40])
                except ValueError:
                    pass

        hints.yoy_pct = yoy

    # ── 자사주 ───────────────────────────────────
    m = _BUYBACK_AMT.search(text)
    if m:
        try:
            hints.buyback_amount = _to_eok(m.group(1), m.group(2))
            hints.raw_hits.append(m.group(0)[:60])
        except (ValueError, ZeroDivisionError):
            pass

    m = _BUYBACK_PCT.search(text)
    if m:
        try:
            hints.buyback_pct = float(m.group(1))
            hints.raw_hits.append(m.group(0)[:60])
        except ValueError:
            pass

    return hints
