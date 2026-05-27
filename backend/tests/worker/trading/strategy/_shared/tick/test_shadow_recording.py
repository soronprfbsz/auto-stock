from app.worker.trading.strategy._shared.tick.tick_evaluator import is_near_miss


def test_near_miss_band_is_recordable():
    assert is_near_miss({"imbalance_ratio": 1.1, "range_position": 0.8}) is True  # imb >= floor 1.0
    assert is_near_miss({"imbalance_ratio": 0.9, "range_position": 0.3}) is True  # range <= ceil 0.6
    assert is_near_miss({"imbalance_ratio": 0.9, "range_position": 0.9}) is False  # both outside
    assert is_near_miss({}) is False
    assert is_near_miss(None) is False
