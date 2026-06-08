"""range_bottom_entry 매크로 컨텍스트 게이트 (`_check_range_bottom_macro_gates`) 단위 테스트.

마하세븐 "1차 눌림 vs distribution top" 구분을 차트 패턴 3개로 근사:

A. 직전 5분봉 2개 연속 음봉 — 매크로 추세 꺾임
B. 매수 체결강도 약화 — 최근 15s 가 60s 평균의 70% 미만 (매수세 회복 안 함)
C. 가격 추가 하락 — 최근 15s 변화 < -0.3% (바닥 안정화 안 함)

1차 눌림이면 B/C 모두 통과. distribution 이면 어느 한쪽 이상 실패.

이전 버전의 절대 % 임계(top_proximity 95%) 는 진짜 1차 눌림(고점-1~5%)도
차단해 마하세븐 정통과 어긋나 폐기.
"""

from collections import deque
from datetime import datetime, timedelta

from app.common.market.timezone import KST
from app.worker.trading.strategy._shared.candle import Candle
from app.worker.trading.strategy._shared.tick.orderbook import OrderbookSnapshot
from app.worker.trading.strategy._shared.tick.tick_evaluator import (
    RANGE_BOTTOM_BEARISH_CANDLES,
    RANGE_BOTTOM_BID_WALL_RATIO_MIN,
    RANGE_BOTTOM_BUY_RATIO_MIN,
    RANGE_BOTTOM_OB_TREND_MIN,
    RANGE_BOTTOM_RECENT_FALL_60S_PCT,
    RANGE_BOTTOM_RECENT_FALL_PCT,
    RANGE_BOTTOM_STRENGTH_FADE_RATIO,
    TickEventEvaluator,
)
from app.worker.trading.strategy._shared.tick.tick_window import Tick, TickWindow


def _make_candle(open_: float, close: float) -> Candle:
    return Candle(
        timestamp=datetime.now(KST),
        open=open_,
        high=max(open_, close) + 1,
        low=min(open_, close) - 1,
        close=close,
        volume=1000,
    )


def _make_n_candles(*pairs: tuple[float, float]) -> list[Candle]:
    """그룹 (open, close) 들을 받아 그룹당 5분봉(=5개 1분봉)을 만들어 최신 먼저 반환."""
    candles: list[Candle] = []
    for go, gc in pairs:
        for _ in range(5):
            candles.append(_make_candle(go, gc))
    return list(reversed(candles))


def _seed_window(
    *,
    prices_15s: list[int],
    prices_baseline: list[int],
    strength_15s: list[float],
    strength_baseline: list[float],
    signs_15s: list[str] | None = None,
    base_time: datetime | None = None,
) -> TickWindow:
    """tick window 에 시뮬 틱을 직접 주입 — add_tick 은 항상 datetime.now() 를
    쓰므로 과거 시간 분포 시뮬용으로 _ticks 리스트에 직접 추가.

    signs_15s: 최근 15s 의 trade_sign 리스트. 미지정 시 모두 "1"(매수) — 기본값으로
    sell-dominated 게이트 false-trigger 방지.
    """
    base_time = base_time or datetime.now(KST)
    w = TickWindow(window_sec=60.0)
    if signs_15s is None:
        signs_15s = ["1"] * len(prices_15s)
    # baseline: 60s ~ 16s 전 (모두 매수 — strength 외 게이트 영향 차단)
    for i, (p, s) in enumerate(zip(prices_baseline, strength_baseline, strict=True)):
        ts = base_time - timedelta(seconds=60 - i * (45 / max(len(prices_baseline) - 1, 1)))
        w._ticks.append(Tick(ts=ts, price=p, volume=100, trade_value=p * 100, exec_strength=s, trade_sign="1"))
    # 최근 15s
    for i, (p, s, sign) in enumerate(zip(prices_15s, strength_15s, signs_15s, strict=True)):
        ts = base_time - timedelta(seconds=15 - i * (15 / max(len(prices_15s), 1)))
        w._ticks.append(Tick(ts=ts, price=p, volume=100, trade_value=p * 100, exec_strength=s, trade_sign=sign))
    # 시간 순 정렬
    w._ticks.sort(key=lambda t: t.ts)
    return w


def _make_orderbook(*, bid_qty1: int, ask_qty1: int, bid_qty2: int = 0, ask_qty2: int = 0) -> OrderbookSnapshot:
    """1~2단 호가 잔량만 채워 OrderbookSnapshot 생성."""
    bid_qtys = [bid_qty1, bid_qty2] + [0] * 8
    ask_qtys = [ask_qty1, ask_qty2] + [0] * 8
    return OrderbookSnapshot(
        ts=datetime.now(KST),
        ask_prices=[10000 + i for i in range(10)],
        bid_prices=[9999 - i for i in range(10)],
        ask_qtys=ask_qtys,
        bid_qtys=bid_qtys,
        total_ask_qty=sum(ask_qtys),
        total_bid_qty=sum(bid_qtys),
    )


# ── A. 5분봉 2개 연속 음봉 게이트 ──


def test_consec_bearish_blocks_two_bearish():
    e = TickEventEvaluator()
    # 그룹 1(과거): open=100→close=98 (음봉), 그룹 2(최신): open=98→close=96 (음봉)
    e._minute_candles["005930"] = _make_n_candles((100, 98), (98, 96))
    block = e._check_range_bottom_macro_gates("005930", 96)
    assert block is not None
    assert "consec_bearish_5m" in block


def test_consec_bearish_passes_when_last_bullish():
    e = TickEventEvaluator()
    e._minute_candles["005930"] = _make_n_candles((100, 98), (98, 100))
    block = e._check_range_bottom_macro_gates("005930", 100)
    assert block is None or "consec_bearish" not in block


def test_consec_bearish_insufficient_candles_skips():
    e = TickEventEvaluator()
    e._minute_candles["005930"] = _make_n_candles((100, 98))  # 5개 1분봉만
    block = e._check_range_bottom_macro_gates("005930", 98)
    assert block is None or "consec_bearish" not in block


# ── B. 매수 체결강도 약화 게이트 ──


def test_strength_fading_blocks():
    """최근 15s 체결강도 50 < baseline 100 × 0.7 = 70 → 차단."""
    e = TickEventEvaluator()
    w = _seed_window(
        prices_15s=[100] * 15,
        prices_baseline=[100] * 45,
        strength_15s=[50.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 100)
    assert block is not None
    assert "strength_fading" in block


def test_strength_recovering_passes():
    """최근 15s 체결강도 90 ≥ baseline 100 × 0.7 = 70 → 통과 (회복 중)."""
    e = TickEventEvaluator()
    w = _seed_window(
        prices_15s=[100] * 15,
        prices_baseline=[100] * 45,
        strength_15s=[90.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 100)
    assert block is None or "strength" not in block


def test_strength_skipped_with_insufficient_ticks():
    """tick_count < 10 이면 데이터 부족으로 게이트 비활성."""
    e = TickEventEvaluator()
    w = _seed_window(
        prices_15s=[100] * 3,
        prices_baseline=[100] * 5,
        strength_15s=[10.0] * 3,
        strength_baseline=[100.0] * 5,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 100)
    # tick_count=8 < 10 → 차단 안 함
    assert block is None or "strength" not in block


# ── C. 가격 추가 하락 게이트 ──


def test_still_falling_blocks():
    """최근 15s 가격 변화 -0.5% < -0.3% 임계 → 차단."""
    e = TickEventEvaluator()
    w = _seed_window(
        prices_15s=[100, 100, 100, 100, 100, 100, 100, 99, 99, 99, 98, 98, 98, 98, 99],  # 100→99 (-1%)
        prices_baseline=[100] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 99)
    # price_change_rate(15s) = (99-100)/100 = -1% < -0.3%
    assert block is not None
    assert "still_falling" in block


def test_stabilized_passes():
    """최근 15s 가격 변화 -0.1% ≥ -0.3% → 통과 (안정화)."""
    e = TickEventEvaluator()
    w = _seed_window(
        prices_15s=[1000, 1000, 1000, 999, 999, 999, 999, 999, 1000, 1000, 999, 999, 999, 999, 999],
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 999)
    # price_change_rate(15s) = (999-1000)/1000 = -0.1% ≥ -0.3% → 통과
    assert block is None or "still_falling" not in block


# ── C2. 60초 추가 하락 게이트 (완만한 falling-knife) ──


def test_still_falling_60s_blocks():
    """60s -1.3% 급락(완만한 칼날)이나 최근 15s는 안정 → 60s 게이트가 차단.

    한켐(2026-06-08): vwap_gap 통과했으나 60s에 걸쳐 -1.33% 하락 중 진입 → 즉시 손절.
    15s 게이트(-0.7%)는 매 구간 ~-0.33%라 못 잡고, 60s 게이트만 잡는다.
    """
    e = TickEventEvaluator()
    # baseline 앞부분(~60~50s 전) 1000, 이후 987 → 60s 변화 -1.3%, 15s 변화 0%.
    # 앞 10틱을 1000으로 둬 60s 경계 틱이 now 미세 진행으로 잘려도 window[0]=1000 유지.
    w = _seed_window(
        prices_15s=[987] * 15,
        prices_baseline=[1000] * 10 + [987] * 35,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 987)
    assert block is not None
    assert "still_falling_60s" in block


def test_still_falling_60s_mild_passes():
    """60s -0.5% 완만 하락 → 60s 게이트 통과(임계 -1.0% 미달)."""
    e = TickEventEvaluator()
    w = _seed_window(
        prices_15s=[987] * 15,
        prices_baseline=[992] * 10 + [987] * 35,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 987)
    assert block is None or "still_falling_60s" not in block


# ── D. 매수/매도 체결량 분리 (trade_sign) ──


def test_sell_dominated_blocks():
    """최근 15s 매수 비율 < 0.35 → 매도세 우세 차단."""
    e = TickEventEvaluator()
    # 매수 5개, 매도 10개 (15초 내). buy_ratio = 5/15 = 0.33 < 0.35
    signs = ["1"] * 5 + ["5"] * 10
    w = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
        signs_15s=signs,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is not None
    assert "sell_dominated" in block


def test_buy_dominated_passes():
    """매수 우세 (≥ 35%) → D 통과."""
    e = TickEventEvaluator()
    signs = ["1"] * 8 + ["5"] * 7  # 8/15 = 0.53
    w = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
        signs_15s=signs,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is None or "sell_dominated" not in block


def test_no_signed_ticks_skips():
    """trade_sign 미지정 (marker 체결만) → 분모 0 → 게이트 비활성."""
    e = TickEventEvaluator()
    w = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
        signs_15s=[""] * 15,  # 모두 미지정
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is None or "sell_dominated" not in block


# ── E. 호가 imbalance 시계열 추세 ──


def test_orderbook_trend_blocks_sustained_sell():
    """최근 5개 imbalance 평균 < 0.7 → 매도세 지속 차단."""
    e = TickEventEvaluator()
    # imbalance = bid/ask. 5개 모두 0.5 → 평균 0.5 < 0.7 → 차단
    history: deque[OrderbookSnapshot] = deque(maxlen=20)
    for _ in range(5):
        history.append(_make_orderbook(bid_qty1=500, ask_qty1=1000))  # imbalance ~0.5
    e._orderbook_history["005930"] = history
    e._orderbooks["005930"] = _make_orderbook(bid_qty1=500, ask_qty1=1000)
    e._tick_windows["005930"] = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    block = e._check_range_bottom_macro_gates("005930", 1000)
    # bid_wall_ratio = 500/1000 = 0.5 → F도 같이 트리거 가능. 어느 것이든 차단되면 OK.
    assert block is not None


def test_orderbook_trend_passes_when_balanced():
    """최근 5개 imbalance 평균 ≥ 0.7 → 통과."""
    e = TickEventEvaluator()
    history: deque[OrderbookSnapshot] = deque(maxlen=20)
    for _ in range(5):
        history.append(_make_orderbook(bid_qty1=900, ask_qty1=1000))  # imbalance ~0.9
    e._orderbook_history["005930"] = history
    e._orderbooks["005930"] = _make_orderbook(bid_qty1=900, ask_qty1=1000)
    e._tick_windows["005930"] = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is None


def test_orderbook_trend_skipped_with_few_snapshots():
    """5개 미만 스냅샷 → 게이트 비활성 (데이터 부족)."""
    e = TickEventEvaluator()
    history: deque[OrderbookSnapshot] = deque(maxlen=20)
    for _ in range(3):
        history.append(_make_orderbook(bid_qty1=100, ask_qty1=10000))
    e._orderbook_history["005930"] = history
    e._orderbooks["005930"] = _make_orderbook(bid_qty1=100, ask_qty1=10000)
    e._tick_windows["005930"] = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    block = e._check_range_bottom_macro_gates("005930", 1000)
    # F 는 트리거되지만 (bid 100/ask 10000=0.01<0.5), E 는 데이터 부족으로 비활성
    if block:
        assert "sell_pressure_sustained" not in block


# ── F. 매수 1단 호가 잔량 두께 ──


def test_thin_bid_wall_blocks():
    """매수 1단 잔량 / 매도 1단 잔량 < 0.5 → 지지선 약함 차단."""
    e = TickEventEvaluator()
    e._orderbooks["005930"] = _make_orderbook(bid_qty1=300, ask_qty1=1000)  # 0.3 < 0.5
    e._tick_windows["005930"] = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is not None
    assert "thin_bid_wall" in block


def test_thick_bid_wall_passes():
    """매수 1단 / 매도 1단 ≥ 0.5 → 통과."""
    e = TickEventEvaluator()
    e._orderbooks["005930"] = _make_orderbook(bid_qty1=600, ask_qty1=1000)  # 0.6 ≥ 0.5
    e._tick_windows["005930"] = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is None or "thin_bid_wall" not in block


def test_no_orderbook_skips_bid_wall_check():
    """호가 미수신 → 게이트 비활성."""
    e = TickEventEvaluator()
    e._tick_windows["005930"] = _seed_window(
        prices_15s=[1000] * 15,
        prices_baseline=[1000] * 45,
        strength_15s=[100.0] * 15,
        strength_baseline=[100.0] * 45,
    )
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is None or "thin_bid_wall" not in block


# ── 통합 시나리오 ──


def test_real_incident_huirim_robot_blocked_by_consec_bearish():
    """5/8 09:35 휴림로봇 사례 — 직전 5분봉 음봉 2개 → A 게이트 차단."""
    e = TickEventEvaluator()
    e._minute_candles["090710"] = _make_n_candles((13600, 13500), (13500, 13430))
    block = e._check_range_bottom_macro_gates("090710", 13430)
    assert block is not None
    assert "consec_bearish_5m" in block


def test_distribution_pattern_blocked_by_strength_fade():
    """distribution: 음봉은 1개만이라 A 통과, 그러나 매수세 약화 → B 차단."""
    e = TickEventEvaluator()
    e._minute_candles["005930"] = _make_n_candles((100, 102), (102, 99))  # 1개만 음봉
    w = _seed_window(
        prices_15s=[100] * 15,
        prices_baseline=[100] * 45,
        strength_15s=[40.0] * 15,
        strength_baseline=[120.0] * 45,
    )
    e._tick_windows["005930"] = w
    block = e._check_range_bottom_macro_gates("005930", 100)
    assert block is not None
    assert "strength_fading" in block


def test_clean_pullback_passes_all_gates():
    """진짜 1차 눌림: 양봉 패턴 + 매수세 회복 + 안정화 + 호가 우세 + 두꺼운 매수벽 → 모든 게이트 통과."""
    e = TickEventEvaluator()
    e._minute_candles["005930"] = _make_n_candles((100, 102), (102, 100))  # 1차 눌림 패턴
    w = _seed_window(
        prices_15s=[1000, 1000, 999, 999, 1000, 1000, 1000, 1000, 1001, 1001, 1000, 1000, 1001, 1001, 1000],
        prices_baseline=[1000] * 45,
        strength_15s=[110.0] * 15,
        strength_baseline=[120.0] * 45,
        signs_15s=["1"] * 10 + ["5"] * 5,  # 매수 우세 (10/15=0.67)
    )
    e._tick_windows["005930"] = w
    history: deque[OrderbookSnapshot] = deque(maxlen=20)
    for _ in range(5):
        history.append(_make_orderbook(bid_qty1=900, ask_qty1=1000))  # imbalance ~0.9
    e._orderbook_history["005930"] = history
    e._orderbooks["005930"] = _make_orderbook(bid_qty1=900, ask_qty1=1000)  # bid_wall ratio 0.9
    block = e._check_range_bottom_macro_gates("005930", 1000)
    assert block is None


# ── 상수 검증 ──


def test_constants_match_intended_values():
    assert RANGE_BOTTOM_BEARISH_CANDLES == 2
    assert RANGE_BOTTOM_STRENGTH_FADE_RATIO == 0.7
    assert RANGE_BOTTOM_RECENT_FALL_PCT == 0.7  # percent. 2026-05-15 분석: 임계값 근처 노이즈 차단 다수 → 0.5 → 0.7
    assert RANGE_BOTTOM_RECENT_FALL_60S_PCT == 1.0  # percent. 2026-06-08 한켐 falling-knife (cf N=169 보수값)
    assert RANGE_BOTTOM_BUY_RATIO_MIN == 0.30  # 2026-05-15 분석: 0.30~0.35 노이즈 차단 다수 → 0.35 → 0.30
    assert RANGE_BOTTOM_OB_TREND_MIN == 0.7
    assert RANGE_BOTTOM_BID_WALL_RATIO_MIN == 0.5
