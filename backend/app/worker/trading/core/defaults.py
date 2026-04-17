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

# 틱 기반 스캘핑 회로차단기 기본값
TICK_CB_MAX_DAILY_LOSSES = 9999
TICK_CB_MAX_DAILY_ENTRIES = 9999
TICK_CB_REENTRY_COOLDOWN_SEC = 30  # 한봉호 스타일: 반복 매매 허용, 30초 쿨다운
