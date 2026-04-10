"""VolumeRatioIndicator 테스트"""

from app.worker.trading.strategy.scalping.indicators.volume_ratio import VolumeRatioIndicator


class TestVolumeRatioIndicatorName:
    def test_name(self):
        indicator = VolumeRatioIndicator()
        assert indicator.name == "volume_ratio"


class TestVolumeRatioIndicatorCalculate:
    def test_calculate_returns_ratio_with_valid_data(self):
        indicator = VolumeRatioIndicator(ma_period=3)
        # volumes[0]=현재, volumes[1:4]=MA 계산용
        # MA = (100+200+300)/3 = 200, ratio = 600/200 = 3.0
        volumes = [600, 100, 200, 300]

        result = indicator.calculate([], volumes=volumes)

        assert result["volume_ratio"] == 3.0
        assert result["volume_ma"] == 200.0
        assert result["current_volume"] == 600
        assert result["threshold"] == 3.0

    def test_calculate_ratio_below_threshold(self):
        indicator = VolumeRatioIndicator(ma_period=3)
        # MA = 200, current = 100 → ratio = 0.5
        volumes = [100, 100, 200, 300]

        result = indicator.calculate([], volumes=volumes)

        assert result["volume_ratio"] == 0.5

    def test_calculate_returns_none_when_insufficient_volumes(self):
        indicator = VolumeRatioIndicator(ma_period=20)
        volumes = [1000, 2000, 3000]  # ma_period+1=21개 미만

        result = indicator.calculate([], volumes=volumes)

        assert result["volume_ratio"] is None
        assert result["volume_ma"] is None
        assert result["current_volume"] is None
        assert result["threshold"] == 3.0

    def test_calculate_returns_none_when_no_volumes_provided(self):
        indicator = VolumeRatioIndicator(ma_period=5)
        prices = [100.0, 101.0, 102.0, 103.0, 104.0, 105.0]

        result = indicator.calculate(prices)

        assert result["volume_ratio"] is None

    def test_calculate_with_zero_ma_volume(self):
        indicator = VolumeRatioIndicator(ma_period=3)
        volumes = [100, 0, 0, 0]

        result = indicator.calculate([], volumes=volumes)

        assert result["volume_ratio"] == 0

    def test_calculate_exact_threshold_volumes(self):
        indicator = VolumeRatioIndicator(ma_period=2, threshold=2.0)
        # MA = (100+100)/2 = 100, current = 200 → ratio = 2.0
        volumes = [200, 100, 100]

        result = indicator.calculate([], volumes=volumes)

        assert result["volume_ratio"] == 2.0
        assert result["threshold"] == 2.0

    def test_calculate_prices_not_required(self):
        """prices 인수 없이도 거래량만으로 계산 가능"""
        indicator = VolumeRatioIndicator(ma_period=3)
        volumes = [300, 100, 100, 100]

        result = indicator.calculate([], volumes=volumes)

        assert result["volume_ratio"] is not None

    def test_calculate_custom_ma_period(self):
        indicator = VolumeRatioIndicator(ma_period=5)
        # ma_period=5이므로 volumes 최소 6개 필요
        volumes = [500, 100, 100, 100, 100, 100]
        # MA = (100*5)/5 = 100, ratio = 500/100 = 5.0

        result = indicator.calculate([], volumes=volumes)

        assert result["volume_ratio"] == 5.0


class TestVolumeRatioIndicatorHasSignal:
    def test_has_signal_returns_buy_when_ratio_exceeds_threshold(self):
        indicator = VolumeRatioIndicator(threshold=3.0)
        result = {
            "volume_ratio": 3.5,
            "volume_ma": 200.0,
            "current_volume": 700,
            "threshold": 3.0,
        }

        signal = indicator.has_signal(result)

        assert signal == "buy"

    def test_has_signal_returns_none_when_ratio_below_threshold(self):
        indicator = VolumeRatioIndicator(threshold=3.0)
        result = {
            "volume_ratio": 2.0,
            "volume_ma": 200.0,
            "current_volume": 400,
            "threshold": 3.0,
        }

        signal = indicator.has_signal(result)

        assert signal is None

    def test_has_signal_returns_none_when_ratio_is_none(self):
        indicator = VolumeRatioIndicator()
        result = {
            "volume_ratio": None,
            "volume_ma": None,
            "current_volume": None,
            "threshold": 3.0,
        }

        signal = indicator.has_signal(result)

        assert signal is None

    def test_has_signal_at_exact_threshold(self):
        indicator = VolumeRatioIndicator(threshold=3.0)
        result = {
            "volume_ratio": 3.0,
            "volume_ma": 200.0,
            "current_volume": 600,
            "threshold": 3.0,
        }

        signal = indicator.has_signal(result)

        assert signal == "buy"

    def test_has_signal_no_sell_signal(self):
        """거래량 비율은 매수 신호만 발생"""
        indicator = VolumeRatioIndicator(threshold=3.0)
        result = {
            "volume_ratio": 10.0,
            "volume_ma": 100.0,
            "current_volume": 1000,
            "threshold": 3.0,
        }

        signal = indicator.has_signal(result)

        assert signal == "buy"
        assert signal != "sell"

    def test_has_signal_uses_threshold_from_result(self):
        """result dict의 threshold를 우선 사용"""
        indicator = VolumeRatioIndicator(threshold=3.0)
        result = {
            "volume_ratio": 4.0,
            "volume_ma": 100.0,
            "current_volume": 400,
            "threshold": 5.0,  # result에서 더 높은 threshold 지정
        }

        signal = indicator.has_signal(result)

        assert signal is None  # 4.0 < 5.0 이므로 신호 없음
