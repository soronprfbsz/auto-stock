"""데이트레이딩 진입 시점 피처 계측 (분석/계측용).

scan_detail context에 남겨 다음 전략튜닝 분석이 "수익 내는 진입조건"을
데이터로 특정할 수 있게 한다. 게이트(order_filter) 판단 로직과는 분리된
순수 계산이며, 여기서 값이 None이어도 매매 동작에는 영향 없다.
"""

from app.worker.trading.strategy._shared.candle import Candle


def compute_entry_features(
    current_price: float,
    vwap: float,
    intraday_high: float,
    candles: list[Candle],
    or_high: float | None = None,
    or_low: float | None = None,
) -> dict:
    """진입 신호 시점 피처 dict. scan_detail context에 합쳐 기록한다.

    - pre5m_change_pct: 직전 5분 모멘텀 ((현재가 - candles[-6].close)/close)
    - vwap_gap_pct: 당일 VWAP 대비 거리 (+면 위, -면 아래)
    - intraday_pullback_pct: 일중 고점 대비 눌림율
    - or_width_pct: 오프닝 레인지 폭 (ORB 신호 진입에만 존재)
    """
    feats: dict = {}

    pre5m: float | None = None
    if len(candles) >= 6 and candles[-6].close > 0:
        pre5m = (current_price - candles[-6].close) / candles[-6].close
    feats["pre5m_change_pct"] = pre5m

    feats["vwap_gap_pct"] = (current_price - vwap) / vwap if vwap > 0 else None
    feats["intraday_pullback_pct"] = (intraday_high - current_price) / intraday_high if intraday_high > 0 else None

    if or_high and or_low and or_high > 0 and or_low > 0:
        mid = (or_high + or_low) / 2
        feats["or_width_pct"] = (or_high - or_low) / mid if mid > 0 else None

    return feats
