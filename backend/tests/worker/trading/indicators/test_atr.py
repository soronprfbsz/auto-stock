"""AtrIndicator 테스트"""

from app.worker.trading.strategy.scalping.indicators.atr import AtrIndicator


class TestAtrIndicatorName:
    def test_name(self):
        indicator = AtrIndicator()
        assert indicator.name == "atr"


class TestAtrIndicatorCalculate:
    def _make_data(self, period: int = 14, extra: int = 0):
        """테스트용 가격/고가/저가 데이터 생성 (최신→과거 순서)"""
        n = period + 1 + extra
        prices = [float(100 + (n - i)) for i in range(n)]
        highs = [p + 2.0 for p in prices]
        lows = [p - 2.0 for p in prices]
        return prices, highs, lows

    def test_calculate_returns_atr_with_valid_data(self):
        indicator = AtrIndicator(period=3)
        prices = [105.0, 103.0, 101.0, 100.0]
        highs = [107.0, 105.0, 103.0, 102.0]
        lows = [103.0, 101.0, 99.0, 98.0]

        result = indicator.calculate(prices, highs=highs, lows=lows)

        assert result["atr"] is not None
        assert result["period"] == 3

    def test_calculate_atr_period_stored(self):
        indicator = AtrIndicator(period=7)
        prices, highs, lows = self._make_data(period=7)

        result = indicator.calculate(prices, highs=highs, lows=lows)

        assert result["period"] == 7

    def test_calculate_true_range_uses_max(self):
        """True Range은 high-low, |high-prev_close|, |low-prev_close| 중 최대값"""
        indicator = AtrIndicator(period=1)
        # prices[0]=현재, prices[1]=이전 종가
        # TR = max(high[0]-low[0], |high[0]-prices[1]|, |low[0]-prices[1]|)
        # TR = max(10-90, |110-100|, |90-100|) = max(20, 10, 10) = 20
        prices = [100.0, 100.0]
        highs = [110.0, 110.0]
        lows = [90.0, 90.0]

        result = indicator.calculate(prices, highs=highs, lows=lows)

        assert result["atr"] == 20.0

    def test_calculate_returns_none_when_insufficient_prices(self):
        indicator = AtrIndicator(period=14)
        prices = [100.0] * 10  # 14+1=15개 미만
        highs = [102.0] * 10
        lows = [98.0] * 10

        result = indicator.calculate(prices, highs=highs, lows=lows)

        assert result["atr"] is None
        assert result["period"] == 14

    def test_calculate_returns_none_when_insufficient_highs(self):
        indicator = AtrIndicator(period=5)
        prices = [100.0] * 6
        highs = [102.0] * 3  # 5+1=6개 미만
        lows = [98.0] * 6

        result = indicator.calculate(prices, highs=highs, lows=lows)

        assert result["atr"] is None

    def test_calculate_returns_none_when_insufficient_lows(self):
        indicator = AtrIndicator(period=5)
        prices = [100.0] * 6
        highs = [102.0] * 6
        lows = [98.0] * 3  # 5+1=6개 미만

        result = indicator.calculate(prices, highs=highs, lows=lows)

        assert result["atr"] is None

    def test_calculate_returns_none_when_no_highs_lows(self):
        indicator = AtrIndicator(period=3)
        prices = [100.0, 101.0, 102.0, 103.0]

        result = indicator.calculate(prices)

        assert result["atr"] is None

    def test_calculate_wilder_smoothing_applied(self):
        """period 이상의 데이터가 있을 때 Wilder smoothing이 적용됨"""
        indicator = AtrIndicator(period=3)
        # period+1+2개 = 6개 데이터 → smoothing 2회 적용
        prices = [106.0, 105.0, 104.0, 103.0, 102.0, 101.0]
        highs = [108.0, 107.0, 106.0, 105.0, 104.0, 103.0]
        lows = [104.0, 103.0, 102.0, 101.0, 100.0, 99.0]

        result = indicator.calculate(prices, highs=highs, lows=lows)

        assert result["atr"] is not None
        assert isinstance(result["atr"], float)

    def test_calculate_default_period_is_14(self):
        indicator = AtrIndicator()
        prices = [100.0] * 5  # 데이터 부족

        result = indicator.calculate(prices)

        assert result["period"] == 14


class TestAtrIndicatorHasSignal:
    def test_has_signal_returns_none_always(self):
        """ATR은 신호를 생성하지 않음"""
        indicator = AtrIndicator()
        result = {"atr": 5.0, "period": 14}

        signal = indicator.has_signal(result)

        assert signal is None

    def test_has_signal_returns_none_when_atr_is_none(self):
        indicator = AtrIndicator()
        result = {"atr": None, "period": 14}

        signal = indicator.has_signal(result)

        assert signal is None

    def test_has_signal_returns_none_with_high_atr(self):
        """ATR이 매우 높아도 신호 없음"""
        indicator = AtrIndicator()
        result = {"atr": 999.99, "period": 14}

        signal = indicator.has_signal(result)

        assert signal is None

    def test_has_signal_returns_none_with_zero_atr(self):
        indicator = AtrIndicator()
        result = {"atr": 0.0, "period": 14}

        signal = indicator.has_signal(result)

        assert signal is None
