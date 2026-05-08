"""range_bottom_entry 매크로 컨텍스트 게이트 (`_check_range_bottom_macro_gates`) 단위 테스트.

5/8 09:35 휴림로봇 13,430 진입(일중 고점 13,650 직후) 사고 분석에서 range_bottom_entry
신호가 distribution top 부근에서 잘못 발동되는 케이스 다수 확인. 마이크로 호가 레인지
하단 조건만으로는 매크로 추세 천장을 구분 못하므로 매크로 게이트 추가:

1. 일중 고점 95%+ 영역 — 추세 천장 부근 노이즈 매수 금지
2. 직전 5분봉 2개 연속 음봉 — 마하세븐 "꺾인 종목 차단"
"""

from datetime import datetime

from app.common.market.timezone import KST
from app.worker.trading.strategy.scalping.candle import Candle
from app.worker.trading.strategy.scalping.tick_evaluator import (
    RANGE_BOTTOM_BEARISH_CANDLES,
    RANGE_BOTTOM_TOP_PROXIMITY,
    TickEventEvaluator,
)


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


# ── 1. 일중 고점 근접도 게이트 ──


def test_top_proximity_blocks_at_peak():
    """일중 고점 13,650 — 13,300 매수 시도(97.4%) 는 차단."""
    e = TickEventEvaluator()
    e._day_high["005930"] = 13650
    block = e._check_range_bottom_macro_gates("005930", 13300)
    assert block is not None
    assert "top_proximity" in block


def test_top_proximity_allows_below_threshold():
    """일중 고점 13,650 — 12,800 매수 시도(93.8%) 는 통과."""
    e = TickEventEvaluator()
    e._day_high["005930"] = 13650
    block = e._check_range_bottom_macro_gates("005930", 12800)
    # 다른 게이트 위반은 없어야 (day_open 미설정)
    assert block is None or "top_proximity" not in block


def test_top_proximity_no_day_high_skips_check():
    """일중 고점 미기록(엔진 초기) 시 게이트 1번은 패스 — 데이터 없으면 차단 못함."""
    e = TickEventEvaluator()
    # day_high 미설정
    block = e._check_range_bottom_macro_gates("005930", 13000)
    # day_open 도 없으니 모두 통과
    assert block is None


# ── 2. 5분봉 2개 연속 음봉 게이트 ──


def test_consec_bearish_blocks_two_bearish():
    """직전 5분봉 2개 모두 음봉이면 차단."""
    e = TickEventEvaluator()
    # 그룹 1(과거): open=100, close=98 (음봉), 그룹 2(최신): open=98, close=96 (음봉)
    e._minute_candles["005930"] = _make_n_candles((100, 98), (98, 96))
    block = e._check_range_bottom_macro_gates("005930", 96)
    assert block is not None
    assert "consec_bearish_5m" in block


def test_consec_bearish_passes_when_last_bullish():
    """직전 5분봉이 양봉이면 통과 (한쪽만 음봉이면 눌림목 가능성)."""
    e = TickEventEvaluator()
    e._minute_candles["005930"] = _make_n_candles((100, 98), (98, 100))
    block = e._check_range_bottom_macro_gates("005930", 100)
    assert block is None or "consec_bearish" not in block


def test_consec_bearish_passes_when_first_bullish():
    """과거 5분봉이 양봉이면 통과 (최신만 음봉)."""
    e = TickEventEvaluator()
    e._minute_candles["005930"] = _make_n_candles((100, 102), (102, 100))
    block = e._check_range_bottom_macro_gates("005930", 100)
    assert block is None or "consec_bearish" not in block


def test_consec_bearish_insufficient_candles_skips():
    """5분봉 2개 미만이면 게이트 자체 비활성 (보수적, false-block 방지)."""
    e = TickEventEvaluator()
    e._minute_candles["005930"] = _make_n_candles((100, 98))  # 5개 1분봉만
    block = e._check_range_bottom_macro_gates("005930", 98)
    assert block is None or "consec_bearish" not in block


# ── 통합 시나리오: 5/8 09:35 휴림로봇 사고 재현 ──


def test_real_incident_huirim_robot_blocked():
    """5/8 09:35 휴림로봇 13,430 매수 시도 — 일중 고점 13,650 (98.4%) + 직전 음봉 2개.

    실제 사고: 매수 직후 -0.52% 손절, 이후 추가 -3% 하락. 두 게이트 중 하나만
    걸려도 차단됨 (top_proximity 가 가장 강력).
    """
    e = TickEventEvaluator()
    e._day_high["090710"] = 13650
    e._minute_candles["090710"] = _make_n_candles((13600, 13500), (13500, 13430))
    block = e._check_range_bottom_macro_gates("090710", 13430)
    assert block is not None


def test_real_incident_clean_pullback_blocked_by_top_proximity():
    """대조 케이스 — 일중 고점 12,800 / 현재 12,500 (97.7%) 라 게이트 1 차단."""
    e = TickEventEvaluator()
    e._day_high["090710"] = 12800
    e._minute_candles["090710"] = _make_n_candles((12300, 12700), (12700, 12500))
    # 12500 / 12800 = 97.7% → top_proximity 차단됨
    block = e._check_range_bottom_macro_gates("090710", 12500)
    assert block is not None
    assert "top_proximity" in block


def test_truly_safe_zone():
    """진짜 안전 영역: 모든 게이트 통과 (94.6% 근접 + 양봉 1 / 음봉 1)."""
    e = TickEventEvaluator()
    e._day_high["005930"] = 13000
    e._minute_candles["005930"] = _make_n_candles((12500, 12700), (12700, 12500))
    # 12300 / 13000 = 94.6% 통과, 음봉 1개만 통과
    block = e._check_range_bottom_macro_gates("005930", 12300)
    assert block is None


# ── 상수 검증 ──


def test_constants_match_intended_values():
    """게이트 임계값이 변경 의도와 일치."""
    assert RANGE_BOTTOM_TOP_PROXIMITY == 0.95
    assert RANGE_BOTTOM_BEARISH_CANDLES == 2
