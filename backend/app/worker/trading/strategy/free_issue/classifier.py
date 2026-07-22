"""무상증자결정 공시 결정적 분류 (free_issue 이벤트 전략).

AI 점수 게이트를 쓰지 않는다 — 신호는 report_nm 의 결정적 사실뿐이다(ADR 0004).
백테스트(shadow_dart_drift.py)와 동일 규칙: 원공시만, 유무상 혼합 제외.
"""

from __future__ import annotations

WITHDRAWAL_KEYWORDS = ("철회", "취소")


def is_original_filing(report_nm: str) -> bool:
    """원공시 여부 — 대괄호 접두([기재정정]·[첨부정정]·[첨부추가] 등)가 없는 최초 접수."""
    return not report_nm.strip().startswith("[")


def is_free_issue(report_nm: str) -> bool:
    """무상증자결정 원공시인가. 유무상증자(혼합)·정정 재공시·철회는 제외."""
    name = report_nm.strip()
    if not is_original_filing(name):
        return False
    if "무상증자결정" not in name:
        return False
    if "유무상" in name:
        return False
    return not any(kw in name for kw in WITHDRAWAL_KEYWORDS)


def is_free_issue_withdrawal(report_nm: str) -> bool:
    """보유 중 이벤트 무효화 공시인가 — 무상증자 관련 철회/취소(정정 포함)."""
    name = report_nm.strip()
    return "무상증자" in name and any(kw in name for kw in WITHDRAWAL_KEYWORDS)
