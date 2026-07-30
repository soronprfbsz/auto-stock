"""한국투자증권 API 요청/응답 Pydantic 모델"""

from pydantic import BaseModel


# 인증
class TokenRequest(BaseModel):
    grant_type: str = "client_credentials"
    appkey: str
    appsecret: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "Bearer"
    expires_in: int = 86400


class ApprovalKeyRequest(BaseModel):
    grant_type: str = "client_credentials"
    appkey: str
    secretkey: str


class ApprovalKeyResponse(BaseModel):
    approval_key: str


# 시세
class StockPrice(BaseModel):
    """현재가 시세"""

    stock_code: str
    stock_name: str = ""
    current_price: int = 0
    change_price: int = 0
    change_rate: float = 0.0
    volume: int = 0
    open_price: int = 0
    high_price: int = 0
    low_price: int = 0
    trading_value: int = 0  # 누적 거래대금 (원)
    market_cap_oku: int = 0  # 시가총액 (억원). KIS hts_avls 매핑 — pump-dump 필터 등에서 사용
    # 전일 대비 거래량 비율 (%, 당일누적/전일종일 ×100). KIS prdy_vrss_vol_rate 매핑.
    # 0 = KIS 미제공(=판정 불가). 등락률순위 API가 prdy_vol 을 안 주는 종목의 RVOL 대체 소스.
    prev_volume_rate_pct: float = 0.0


class AskingPrice(BaseModel):
    """호가 정보"""

    stock_code: str
    ask_prices: list[int] = []  # 매도 호가 (1~10)
    bid_prices: list[int] = []  # 매수 호가 (1~10)
    ask_volumes: list[int] = []  # 매도 잔량
    bid_volumes: list[int] = []  # 매수 잔량


class DailyPrice(BaseModel):
    """일자별 시세"""

    date: str
    close_price: int = 0
    open_price: int = 0
    high_price: int = 0
    low_price: int = 0
    volume: int = 0


class MinutePrice(BaseModel):
    """분봉 데이터"""

    time: str
    close_price: int = 0
    open_price: int = 0
    high_price: int = 0
    low_price: int = 0
    volume: int = 0


class RankItem(BaseModel):
    """순위분석 결과 항목"""

    stock_code: str
    stock_name: str
    current_price: int
    change_rate: float
    volume: int
    prev_volume: int = 0
    volume_change_rate: float = 0.0


class IndexPrice(BaseModel):
    """국내업종 현재 지수"""

    index_code: str  # 0001=KOSPI, 1001=KOSDAQ
    value: float  # 현재 지수
    change: float  # 전일대비
    change_rate: float  # 전일대비율 (%)


class IndexDailyBar(BaseModel):
    """국내업종 일자별 지수 OHLC (지수는 실수값)"""

    date: str  # YYYYMMDD
    open: float
    high: float
    low: float
    close: float
    volume: int | None = None


# 주문
class OrderRequest(BaseModel):
    """주문 요청"""

    stock_code: str
    quantity: int
    price: int = 0
    order_type: str = "00"  # 00: 지정가, 01: 시장가


class OrderResponse(BaseModel):
    """주문 응답"""

    order_no: str = ""
    order_time: str = ""
    is_success: bool = False
    message: str = ""


# 체결내역
class ExecutionItem(BaseModel):
    """당일 체결 내역"""

    order_date: str = ""
    order_no: str = ""
    stock_code: str = ""
    stock_name: str = ""
    side: str = ""  # "buy" or "sell"
    quantity: int = 0
    price: int = 0
    total_amount: int = 0
    order_time: str = ""


class ExecutionSummary(BaseModel):
    """당일 체결 요약 (KIS output2)"""

    buy_count: int = 0
    sell_count: int = 0
    buy_amount: int = 0
    sell_amount: int = 0
    total_count: int = 0
    realized_profit: int = 0
    items: list[ExecutionItem] = []


# 잔고
class BalanceItem(BaseModel):
    """보유 종목"""

    stock_code: str
    stock_name: str = ""
    quantity: int = 0
    sellable_quantity: int = 0  # 주문가능수량 (ord_psbl_qty)
    average_price: int = 0
    current_price: int = 0
    eval_amount: int = 0
    profit_loss: int = 0
    profit_rate: float = 0.0


class BalanceSummary(BaseModel):
    """계좌 잔고 요약"""

    total_eval_amount: int = 0  # 총 평가금액 (주식 + 현금)
    stock_eval_amount: int = 0  # 유가증권 평가금액 (주식만)
    total_profit_loss: int = 0  # 평가손익 합계
    deposit: int = 0  # 예수금 총액 (입금 총액)
    next_day_settlement_amount: int = 0  # 익일정산금액 (D+1)
    d2_settlement_amount: int = 0  # 가수도정산금액 (실무상 D+2 정산 성격)
    purchase_amount: int = 0  # 매입금액 합계
    net_asset: int = 0  # 순자산금액
    items: list[BalanceItem] = []


class AccountAssetSummary(BaseModel):
    """투자계좌 자산현황 (inquire-account-balance output2)

    KIS HTS의 "총자산"·"평가손익"과 일치하는 값을 제공한다. inquire-balance의
    output2(tot_evlu_amt 등)는 미정산 매도대금까지 합쳐 총자산을 부풀리므로
    HTS 표시와 어긋날 수 있다.
    """

    total_asset_amount: int = 0  # 총자산 (tot_asst_amt) — HTS "총자산"
    purchase_amount_total: int = 0  # 매입금액 합계 (pchs_amt_smtl)
    evaluation_amount_total: int = 0  # 평가금액 합계 (evlu_amt_smtl, 보유주식 평가)
    evaluation_profit_loss: int = 0  # 평가손익 합계 (evlu_pfls_amt_smtl)
    deposit: int = 0  # 예수금 (dncl_amt)
