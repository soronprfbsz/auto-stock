"""상한가 근접 판정 유틸.

한국 증권 KOSPI/KOSDAQ 는 전일 종가 대비 ±30% 일일 가격제한폭이 있다.
당일매수-당일매도(스캘핑/데이트레이딩) 전략은 상한가 부근에서 진입하면:
  1. 추가 상승 여력이 사라져 TP 도달 확률 급락
  2. 상한가 체결 시 호가 동결로 매도 타이밍 확보 불가

따라서 change_pct 가 임계(기본 25%) 이상이면 진입을 차단한다.
"""

from __future__ import annotations

# 진입 차단 기본 임계 — 상한가(30%) 까지 5%p 여유.
# 25% 도달 시점은 이미 추가 상승 여력이 제한적이므로 당일매매 기대값이 음수.
DEFAULT_NEAR_UPPER_LIMIT_PCT = 0.25

# 한국 증시 일일 가격 제한폭 (참조용)
KOREA_DAILY_LIMIT_PCT = 0.30


def is_near_upper_limit(
    current_price: float,
    prev_close: float,
    threshold_pct: float = DEFAULT_NEAR_UPPER_LIMIT_PCT,
) -> bool:
    """현재가가 전일 종가 대비 threshold_pct 이상 상승했으면 True.

    prev_close 가 0 이하(미확보)면 False — 보수적으로 차단하지 않는다.
    """
    if prev_close <= 0:
        return False
    change_ratio = (current_price - prev_close) / prev_close
    return change_ratio >= threshold_pct
