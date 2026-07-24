"""엔진 공통 기본값 — 하드코딩 대신 여기서 관리"""

from app.config import settings

# 캔들 관련
MIN_CANDLES_FOR_EVAL = 15
ATR_PERIOD = 14
MAX_CANDLES_TRACKED = 200

# 포지션
DEFAULT_INITIAL_CAPITAL = 10_000_000  # deprecated: CapitalManager 미주입 시 fallback 전용

# 주기 (초)
HOLDING_CHECK_INTERVAL_SEC = 30
KIS_SYNC_INTERVAL_SEC = 30
KIS_SELL_PENDING_TIMEOUT_SEC = KIS_SYNC_INTERVAL_SEC * 2  # 매도 체결 후 KIS sync 확인 대기

# 매도 에스컬레이션 워치독 (ADR 0005) — 전략 공통 보험 계층
SELL_ESCALATION_AFTER_SEC = 90  # 미체결 매도 → 시장가 정정까지 대기
# 연속거래 마감(15:20)까지 정정 — 이후 15:20~15:30 동시호가 접수 주문은 대기가 정상이라 제외.
# 구 15:18은 장 마감 직전 미체결 매도가 90초 age 도달 시 창 밖으로 떨어져 종일 방치되는
# 갭이 있어 15:20(연속거래 마감)으로 확대 (2026-07-24).
SELL_ESCALATION_WINDOW_END = (15, 20)
SELL_LOCKED_ALERT_AFTER_SEC = 300  # 시장가로도 미체결(하한가 잠김·거래정지 의심) 알림 임계

# Redis Streams
STREAM_KEY = "stream:market:tick"
STREAM_MAXLEN = 10000

# Redis Pub/Sub — 전략 엔진이 콜렉터에 구독 요청
SUBSCRIBE_REQUEST_CHANNEL = "collector:subscribe_request"

# 환경
IS_DEV = settings.app_env == "development"

# 주문 상태 상수 — KIS 체결 확인 기반
# filled: KIS 체결내역에서 실제 체결 확인됨
# unconfirmed: KIS 주문 접수 성공했으나 체결내역 미확인 (5회 재시도 후에도)
# simulated: DRY_RUN 모드 (IS_DEV)
FILLED_STATUSES = ("filled", "simulated")
# 매수 시: unconfirmed도 보유로 간주 (보수적 — 매수됐을 가능성 높음)
BUY_SUCCESS_STATUSES = ("filled", "simulated", "unconfirmed")
# 매도 시: unconfirmed는 성공으로 간주하지 않음 (보유 차감 안 함)
SELL_SUCCESS_STATUSES = ("filled", "simulated")
# 통계/UI 집계용 — 실제 발생한 모든 거래 포함 (확정/모의/미확인)
# 모의투자 KIS API 특성상 개별 체결내역 미지원으로 unconfirmed가 실제 체결된 거래를 포함할 수 있음
EXECUTED_TRADE_STATUSES = ("filled", "simulated", "unconfirmed")

# 틱 기반 스캘핑 — 재진입 cooldown (halt 로직 제거: 설정 UI 미노출)
TICK_CB_REENTRY_COOLDOWN_SEC = 30  # 한봉호 스타일: 반복 매매 허용, 30초 쿨다운
