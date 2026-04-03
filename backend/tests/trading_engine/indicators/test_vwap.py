"""VwapIndicator 테스트"""

from app.worker.trading.strategy.scalping.indicators.vwap import VwapIndicator


class TestVwapIndicatorName:
    def test_name(self):
        indicator = VwapIndicator()
        assert indicator.name == "vwap"


class TestVwapIndicatorCalculate:
    def test_calculate_returns_vwap_with_valid_data(self):
        indicator = VwapIndicator(min_bars=5)
        prices = [110.0, 105.0, 100.0, 95.0, 90.0]
        volumes = [1000, 2000, 1500, 1000, 500]

        result = indicator.calculate(prices, volumes=volumes)

        assert result["vwap"] is not None
        assert result["current_price"] == 110.0
        assert result["price_vs_vwap"] is not None

    def test_calculate_vwap_value_correct(self):
        indicator = VwapIndicator(min_bars=3)
        # 단순 케이스: 동일 가격, 동일 거래량 → VWAP = 가격
        prices = [100.0, 100.0, 100.0]
        volumes = [1000, 1000, 1000]

        result = indicator.calculate(prices, volumes=volumes)

        assert result["vwap"] == 100.0
        assert result["price_vs_vwap"] == 0.0

    def test_calculate_weighted_vwap(self):
        indicator = VwapIndicator(min_bars=2)
        # price=200, vol=1 / price=100, vol=1 → VWAP = 150
        prices = [200.0, 100.0]
        volumes = [1, 1]

        result = indicator.calculate(prices, volumes=volumes)

        assert result["vwap"] == 150.0
        assert result["current_price"] == 200.0
        # deviation: (200 - 150) / 150 * 100 ≈ 33.33
        assert result["price_vs_vwap"] == round((200.0 - 150.0) / 150.0 * 100, 2)

    def test_calculate_returns_none_when_insufficient_prices(self):
        indicator = VwapIndicator(min_bars=5)
        prices = [100.0, 99.0]  # 5개 미만
        volumes = [1000, 1000]

        result = indicator.calculate(prices, volumes=volumes)

        assert result["vwap"] is None
        assert result["current_price"] is None
        assert result["price_vs_vwap"] is None

    def test_calculate_returns_none_when_insufficient_volumes(self):
        indicator = VwapIndicator(min_bars=5)
        prices = [100.0, 101.0, 102.0, 103.0, 104.0]
        volumes = [1000, 2000]  # 5개 미만

        result = indicator.calculate(prices, volumes=volumes)

        assert result["vwap"] is None
        assert result["current_price"] is None
        assert result["price_vs_vwap"] is None

    def test_calculate_returns_none_when_no_volumes_provided(self):
        indicator = VwapIndicator(min_bars=3)
        prices = [100.0, 101.0, 102.0]

        result = indicator.calculate(prices)

        assert result["vwap"] is None

    def test_calculate_returns_none_when_total_volume_is_zero(self):
        indicator = VwapIndicator(min_bars=3)
        prices = [100.0, 101.0, 102.0]
        volumes = [0, 0, 0]

        result = indicator.calculate(prices, volumes=volumes)

        assert result["vwap"] is None

    def test_calculate_price_below_vwap(self):
        indicator = VwapIndicator(min_bars=2)
        # 현재가가 VWAP보다 낮은 경우
        # price=80, vol=1 / price=120, vol=3 → VWAP = (80+360)/4 = 110
        prices = [80.0, 120.0]
        volumes = [1, 3]

        result = indicator.calculate(prices, volumes=volumes)

        assert result["vwap"] == 110.0
        assert result["price_vs_vwap"] < 0


class TestVwapIndicatorHasSignal:
    def test_has_signal_returns_buy_when_price_below_threshold(self):
        indicator = VwapIndicator(deviation_threshold=2.0)
        result = {"vwap": 100.0, "current_price": 97.0, "price_vs_vwap": -3.0}

        signal = indicator.has_signal(result)

        assert signal == "buy"

    def test_has_signal_returns_sell_when_price_above_threshold(self):
        indicator = VwapIndicator(deviation_threshold=2.0)
        result = {"vwap": 100.0, "current_price": 103.0, "price_vs_vwap": 3.0}

        signal = indicator.has_signal(result)

        assert signal == "sell"

    def test_has_signal_returns_none_when_within_threshold(self):
        indicator = VwapIndicator(deviation_threshold=2.0)
        result = {"vwap": 100.0, "current_price": 101.0, "price_vs_vwap": 1.0}

        signal = indicator.has_signal(result)

        assert signal is None

    def test_has_signal_returns_none_when_deviation_is_none(self):
        indicator = VwapIndicator()
        result = {"vwap": None, "current_price": None, "price_vs_vwap": None}

        signal = indicator.has_signal(result)

        assert signal is None

    def test_has_signal_at_exact_negative_threshold(self):
        indicator = VwapIndicator(deviation_threshold=2.0)
        result = {"vwap": 100.0, "current_price": 98.0, "price_vs_vwap": -2.0}

        signal = indicator.has_signal(result)

        assert signal == "buy"

    def test_has_signal_at_exact_positive_threshold(self):
        indicator = VwapIndicator(deviation_threshold=2.0)
        result = {"vwap": 100.0, "current_price": 102.0, "price_vs_vwap": 2.0}

        signal = indicator.has_signal(result)

        assert signal == "sell"

    def test_custom_deviation_threshold(self):
        indicator = VwapIndicator(deviation_threshold=5.0)
        # 3% 편차는 5% 임계값 미만 → 신호 없음
        result = {"vwap": 100.0, "current_price": 97.0, "price_vs_vwap": -3.0}

        signal = indicator.has_signal(result)

        assert signal is None
