"""Trading Engine 공통 상수"""

# 종목당 전략 평가 쿨다운 (초)
EVAL_COOLDOWN_SEC = 30

# 시초가 후 신규 진입 대기 시간 (분) — KST 09:00~09:30 거래 금지
MARKET_OPEN_BUFFER_MIN = 30

# 장마감 강제 청산 시각 (KST)
MARKET_CLOSE_EXIT_HOUR = 15
MARKET_CLOSE_EXIT_MIN = 20

# AI가 지표와 반대 방향을 강한 확신으로 제시할 때만 예외 차단
AI_BLOCK_MIN_CONFIDENCE = 0.7
