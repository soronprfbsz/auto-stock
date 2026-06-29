"""한국투자증권 API 상수 정의 (도메인, tr_id 매핑)"""

# 도메인 URL
REAL_DOMAIN = "https://openapi.koreainvestment.com:9443"
MOCK_DOMAIN = "https://openapivts.koreainvestment.com:29443"

# WebSocket URL
REAL_WS_URL = "ws://ops.koreainvestment.com:21000"
MOCK_WS_URL = "ws://ops.koreainvestment.com:31000"

# API 호출 제한
# 실전은 기존 20req/s를 유지하고, 모의는 네트워크 지터 감안하여 여유 있게 제한한다.
REAL_RATE_LIMIT_PER_SEC = 20
MOCK_RATE_LIMIT_PER_SEC = 4

# 토큰 유효 시간 (초)
TOKEN_EXPIRE_SEC = 86400  # 24시간

# WebSocket 최대 구독 종목 수
MAX_WS_SUBSCRIPTIONS = 40

# 장 운영시간 (KST)
MARKET_OPEN_HOUR = 9
MARKET_OPEN_MINUTE = 0
MARKET_CLOSE_HOUR = 15
MARKET_CLOSE_MINUTE = 30
PRE_MARKET_HOUR = 8
PRE_MARKET_MINUTE = 30

# tr_id 매핑 (실전/모의)
TR_ID_MAP: dict[str, dict[str, str]] = {
    # 주문
    "buy": {"real": "TTTC0802U", "mock": "VTTC0802U"},
    "sell": {"real": "TTTC0801U", "mock": "VTTC0801U"},
    "cancel": {"real": "TTTC0803U", "mock": "VTTC0803U"},
    "modify": {"real": "TTTC0803U", "mock": "VTTC0803U"},
    # 조회
    "balance": {"real": "TTTC8434R", "mock": "VTTC8434R"},
    "executions": {"real": "TTTC8001R", "mock": "VTTC8001R"},
    "buyable": {"real": "TTTC8908R", "mock": "VTTC8908R"},
    "account_balance": {"real": "CTRP6548R", "mock": "VTRP6548R"},
    # 시세 (실전/모의 동일)
    "price": {"real": "FHKST01010100", "mock": "FHKST01010100"},
    "asking_price": {"real": "FHKST01010200", "mock": "FHKST01010200"},
    "daily_price": {"real": "FHKST01010400", "mock": "FHKST01010400"},
    "minute_chart": {"real": "FHKST03010200", "mock": "FHKST03010200"},
    "minute_by_date": {"real": "FHKST03010230", "mock": "FHKST03010230"},
    "daily_itemchartprice": {"real": "FHKST03010100", "mock": "FHKST03010100"},
    # 국내업종 현재지수 (실전/모의 동일)
    "index_price": {"real": "FHPUP02100000", "mock": "FHPUP02100000"},
    # 국내업종 일자별 지수 (일/주/월/년, 실전/모의 동일)
    "index_daily": {"real": "FHKUP03500100", "mock": "FHKUP03500100"},
    # 순위분석 (실전/모의 동일)
    "volume_rank": {"real": "FHPST01710000", "mock": "FHPST01710000"},
    "change_rank": {"real": "FHPST01700000", "mock": "FHPST01700000"},
    # 상품기본조회 — 종목명(약어명) 조회용. inquire-price는 hts_kor_isnm를 빈값으로 반환.
    "search_info": {"real": "CTPF1604R", "mock": "CTPF1604R"},
}

# WebSocket tr_id (실전/모의 공통)
WS_TR_ID = {
    "tick": "H0STCNT0",  # 실시간 체결가
    "asking": "H0STASP0",  # 실시간 호가
}

# 체결 통보 tr_id (실전/모의 구분)
WS_EXECUTION_TR_ID = {
    "real": "H0STCNI0",
    "mock": "H0STCNI9",
}

# API 경로
API_PATHS = {
    "token": "/oauth2/tokenP",
    "revoke_token": "/oauth2/revokeP",
    "hashkey": "/uapi/hashkey",
    "approval_key": "/oauth2/Approval",
    "order_cash": "/uapi/domestic-stock/v1/trading/order-cash",
    "order_cancel": "/uapi/domestic-stock/v1/trading/order-rvsecncl",
    "balance": "/uapi/domestic-stock/v1/trading/inquire-balance",
    "executions": "/uapi/domestic-stock/v1/trading/inquire-daily-ccld",
    "buyable": "/uapi/domestic-stock/v1/trading/inquire-psbl-order",
    "account_balance": "/uapi/domestic-stock/v1/trading/inquire-account-balance",
    "price": "/uapi/domestic-stock/v1/quotations/inquire-price",
    "asking_price": "/uapi/domestic-stock/v1/quotations/inquire-asking-price-exp-ccn",
    "daily_price": "/uapi/domestic-stock/v1/quotations/inquire-daily-price",
    "minute_chart": "/uapi/domestic-stock/v1/quotations/inquire-time-itemchartprice",
    "minute_by_date": "/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice",
    "daily_itemchartprice": "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
    "index_price": "/uapi/domestic-stock/v1/quotations/inquire-index-price",
    "index_daily": "/uapi/domestic-stock/v1/quotations/inquire-daily-indexchartprice",
    "volume_rank": "/uapi/domestic-stock/v1/quotations/volume-rank",
    "change_rank": "/uapi/domestic-stock/v1/ranking/fluctuation",
    "search_info": "/uapi/domestic-stock/v1/quotations/search-stock-info",
}


def get_domain(is_real: bool) -> str:
    """실전/모의 도메인 반환"""
    return REAL_DOMAIN if is_real else MOCK_DOMAIN


def get_ws_url(is_real: bool) -> str:
    """실전/모의 WebSocket URL 반환"""
    return REAL_WS_URL if is_real else MOCK_WS_URL


def get_tr_id(name: str, is_real: bool) -> str:
    """실전/모의 tr_id 반환"""
    env = "real" if is_real else "mock"
    return TR_ID_MAP[name][env]


def get_rate_limit_per_sec(is_real: bool) -> int:
    """실전/모의 REST API 초당 호출 제한 반환"""
    return REAL_RATE_LIMIT_PER_SEC if is_real else MOCK_RATE_LIMIT_PER_SEC
