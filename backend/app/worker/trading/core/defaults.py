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
KIS_SYNC_INTERVAL_SEC = 60
KIS_SELL_PENDING_TIMEOUT_SEC = KIS_SYNC_INTERVAL_SEC * 2  # 매도 체결 후 KIS sync 확인 대기

# Redis Streams
STREAM_KEY = "stream:market:tick"
STREAM_MAXLEN = 10000

# Redis Pub/Sub — 전략 엔진이 콜렉터에 구독 요청
SUBSCRIBE_REQUEST_CHANNEL = "collector:subscribe_request"

# 환경
IS_DEV = settings.app_env == "development"

# Phase 2: 틱 기반 스캘핑 모드
SCALPING_TICK_MODE_OPTIONS = ("off", "shadow", "paper", "live")

# 틱 진입 회로차단기 기본값
TICK_CB_MAX_DAILY_LOSSES = 99
TICK_CB_MAX_DAILY_ENTRIES = 9999
TICK_CB_REENTRY_COOLDOWN_SEC = 300

# 틱 진입 포지션 비율 (전체 자본 대비)
TICK_POSITION_RATIO = 0.02
