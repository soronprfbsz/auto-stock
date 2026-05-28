"""Trading Engine 공통 상수"""

# 종목당 전략 평가 쿨다운 (초)
EVAL_COOLDOWN_SEC = 30

# 시초가 후 신규 진입 대기 시간 (분) — KST 09:00~09:30 거래 금지
MARKET_OPEN_BUFFER_MIN = 30

# 장마감 강제 청산 시각 (KST). 스캘핑은 이 시각 이후 신규 진입 차단 + 강제 청산.
# 15:00~15:05 동안 daytrading/closing_price/breakout/pullback 등이 동시 청산으로
# KIS 부하가 큼 → 스캘핑은 그 충돌을 피해 15:05 까지로 진입 윈도우를 줄인다.
MARKET_CLOSE_EXIT_HOUR = 15
MARKET_CLOSE_EXIT_MIN = 5

# 스캘핑 진입창 마감 시각 (KST). scalping_vwap 은 오전 한정 전략으로
# strategy_config.scalping_vwap.max_entry_hhmm=1100 이후 신규 진입을 차단한다.
# collector 스크리닝과 tick 호가 폴링도 이 시각 이후엔 의미가 없으므로
# 같은 시각으로 윈도우를 끊어 KIS rate limit 낭비(11:00~15:05)를 제거한다.
# strategy_config 의 max_entry_hhmm 을 변경하면 여기도 함께 갱신할 것.
SCALPING_ENTRY_CUTOFF_HOUR = 11
SCALPING_ENTRY_CUTOFF_MIN = 0

# 스캘핑 강제 청산 + 엔진 sleep 진입 시각 (KST).
# 진입 마감(11:00) + max_hold 5분(timeout=300s) + 슬랙 2분 = 11:07.
# 이 시각 이후 tick 엔진은 잔여 보유분을 일괄 시장가 청산하고 다음 장까지 sleep.
# 다른 전략은 MARKET_CLOSE_EXIT(15:05)을 따로 사용하므로 영향 없음.
SCALPING_FORCE_EXIT_HOUR = 11
SCALPING_FORCE_EXIT_MIN = 7

# AI가 지표와 반대 방향을 강한 확신으로 제시할 때만 예외 차단
AI_BLOCK_MIN_CONFIDENCE = 0.7
