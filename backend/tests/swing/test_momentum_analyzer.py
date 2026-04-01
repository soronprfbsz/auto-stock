"""MomentumAnalyzer 단위 테스트"""

import pytest

from app.worker.swing.momentum_analyzer import MomentumAnalyzer, MomentumSignal


def test_detect_volume_surge():
    """거래량 3배 이상 + 양봉이면 volume_surge 시그널"""
    analyzer = MomentumAnalyzer(volume_surge_ratio=3.0)
    candles = _make_candles(days=21, avg_volume=100_000, last_volume=400_000, last_bullish=True)
    signals = analyzer.detect_signals(candles)
    assert any(s.signal_type == "volume_surge" for s in signals)


def test_no_signal_on_low_volume():
    """거래량이 평균 이하면 시그널 없음"""
    analyzer = MomentumAnalyzer(volume_surge_ratio=3.0)
    candles = _make_candles(days=21, avg_volume=100_000, last_volume=90_000, last_bullish=True)
    signals = analyzer.detect_signals(candles)
    assert not any(s.signal_type == "volume_surge" for s in signals)


def test_no_signal_on_bearish_candle():
    """음봉이면 거래량 높아도 volume_surge 없음"""
    analyzer = MomentumAnalyzer(volume_surge_ratio=3.0)
    candles = _make_candles(days=21, avg_volume=100_000, last_volume=400_000, last_bullish=False)
    signals = analyzer.detect_signals(candles)
    assert not any(s.signal_type == "volume_surge" for s in signals)


def test_detect_breakout():
    """20일 고가 돌파 + 거래량 2배면 breakout 시그널"""
    analyzer = MomentumAnalyzer(breakout_lookback_days=20)
    candles = _make_candles_with_breakout(days=21, high_range=(9000, 10000), breakout_close=10500, breakout_volume_ratio=2.5)
    signals = analyzer.detect_signals(candles)
    assert any(s.signal_type == "breakout" for s in signals)


def test_no_breakout_without_volume():
    """고가 돌파해도 거래량 부족하면 breakout 없음"""
    analyzer = MomentumAnalyzer(breakout_lookback_days=20)
    candles = _make_candles_with_breakout(days=21, high_range=(9000, 10000), breakout_close=10500, breakout_volume_ratio=1.0)
    signals = analyzer.detect_signals(candles)
    assert not any(s.signal_type == "breakout" for s in signals)


def test_detect_golden_cross():
    """5MA > 20MA 상향돌파 + 거래량 증가면 golden_cross 시그널"""
    analyzer = MomentumAnalyzer(golden_cross_fast=5, golden_cross_slow=20)
    candles = _make_candles_golden_cross(days=25)
    signals = analyzer.detect_signals(candles)
    assert any(s.signal_type == "golden_cross" for s in signals)


def test_insufficient_data_returns_empty():
    """데이터 부족하면 빈 리스트"""
    analyzer = MomentumAnalyzer()
    signals = analyzer.detect_signals([{"open": 100, "high": 110, "low": 90, "close": 105, "volume": 1000}])
    assert signals == []


def test_signal_has_stock_code():
    """시그널에 stock_code가 설정됨"""
    analyzer = MomentumAnalyzer(volume_surge_ratio=3.0)
    candles = _make_candles(days=21, avg_volume=100_000, last_volume=400_000, last_bullish=True)
    signals = analyzer.detect_signals(candles, stock_code="005930")
    assert all(s.stock_code == "005930" for s in signals)


# ── 테스트 헬퍼 ──────────────────────────────────────


def _make_candles(days, avg_volume, last_volume, last_bullish):
    """단순 캔들 리스트 생성 (최신→과거 순서)"""
    candles = []
    for i in range(days):
        if i == 0:
            o, c = (10000, 10200) if last_bullish else (10200, 10000)
            v = last_volume
        else:
            o, c = 10000, 10000
            v = avg_volume
        candles.append({"open": o, "high": max(o, c) + 100, "low": min(o, c) - 100, "close": c, "volume": v})
    return candles


def _make_candles_with_breakout(days, high_range, breakout_close, breakout_volume_ratio):
    candles = []
    avg_vol = 100_000
    for i in range(days):
        if i == 0:
            candles.append({"open": 10000, "high": breakout_close + 100, "low": 9900, "close": breakout_close, "volume": int(avg_vol * breakout_volume_ratio)})
        else:
            h = high_range[0] + (high_range[1] - high_range[0]) * (i / days)
            candles.append({"open": 9500, "high": int(h), "low": 9400, "close": 9600, "volume": avg_vol})
    return candles


def _make_candles_golden_cross(days):
    """골든크로스 발생 데이터 생성 (최신→과거 순서)

    최근 5일: 급등 (5MA가 20MA를 상향 돌파), 거래량 증가
    직전 5일: 저점 횡보 (5MA <= 20MA 상태)
    그 이전: 중간값 횡보 (20MA 기준선 형성)
    """
    candles = []
    for i in range(days):
        if i < 5:
            # 최근 5일 급등: 5MA를 20MA 위로 밀어올림
            price = 12000 - i * 200
            volume = 200_000
        elif i < 10:
            # 직전 5일: 저점 (5MA가 20MA 아래)
            price = 8800 + (i - 5) * 50
            volume = 80_000
        else:
            # 그 이전: 점진 하락 (20MA 기준선)
            price = 9400 - (i - 10) * 20
            volume = 80_000
        candles.append({"open": price - 50, "high": price + 100, "low": price - 100, "close": price, "volume": volume})
    return candles
