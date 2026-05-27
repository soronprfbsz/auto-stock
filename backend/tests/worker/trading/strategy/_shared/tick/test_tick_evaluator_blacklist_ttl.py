"""tick_evaluator 의 blacklist TTL configurable 동작 테스트.

운영 데이터(2026-05-13~14)에서 low_tick_rate 4,785건 / 전체 blacklist 7,444건이
누적되어 5/14 10시 이후 candidate 3,045건 모두 reject 되어 거래 0건. blacklist TTL
을 종류별로 운영 config 로 튜닝 가능하게 만들어 회복 시간을 단축할 수 있어야 한다.
"""

from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy._shared.tick.tick_evaluator import TickEventEvaluator

KST = timezone(timedelta(hours=9))


def _feed_tick(evaluator: TickEventEvaluator, stock_code: str, price: int) -> None:
    evaluator.on_tick(
        stock_code,
        {
            "type": "tick",
            "current_price": price,
            "accumulated_volume": 1000,
            "accumulated_trade_value": price * 1000,
            "volume": 1000,
            "execution_strength": 150.0,
            "trade_sign": "1",
        },
    )


class TestBlacklistTtlOverride:
    def test_low_tick_rate_default_ttl_one_minute(self):
        """기본값: low_tick_rate blacklist 는 1분 후 자동 해제."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=120)
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 5000)  # 1틱만 — tick_rate 미달 → blacklist
        ev.evaluate_with_reason("012800")

        # 30초 후엔 여전히 blacklisted, 70초 후엔 해제
        now = datetime.now(KST)
        assert ev.is_blacklisted("012800", now + timedelta(seconds=30)) is True
        assert ev.is_blacklisted("012800", now + timedelta(seconds=70)) is False

    def test_configure_can_shorten_low_tick_rate_ttl(self):
        """configure_screening 으로 low_tick_rate TTL 을 10초 등으로 단축 가능."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=120)
        # TTL 분 단위라 0 이면 즉시 해제 (만료 시각이 현재 시각과 동일 → is_blacklisted False)
        ev.configure_screening(blacklist_ttl_min={"low_tick_rate": 0})
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 5000)
        ev.evaluate_with_reason("012800")

        now = datetime.now(KST)
        # 30초 후엔 이미 해제됨 (TTL=0)
        assert ev.is_blacklisted("012800", now + timedelta(seconds=30)) is False

    def test_constructor_seeds_blacklist_ttl(self):
        """__init__ 에 blacklist_ttl_min 을 직접 주입할 수 있다."""
        ev = TickEventEvaluator(
            min_signals=2,
            min_tick_rate_per_min=120,
            blacklist_ttl_min={"low_tick_rate": 0},
        )
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 5000)
        ev.evaluate_with_reason("012800")

        now = datetime.now(KST)
        assert ev.is_blacklisted("012800", now + timedelta(seconds=30)) is False

    def test_unknown_ttl_key_is_ignored(self):
        """알 수 없는 키는 무시되며 기본 동작이 깨지지 않는다."""
        ev = TickEventEvaluator(min_signals=2, min_tick_rate_per_min=120)
        ev.configure_screening(blacklist_ttl_min={"nonexistent": 999})
        ev.update_prev_close("012800", 1650)
        _feed_tick(ev, "012800", 5000)
        ev.evaluate_with_reason("012800")

        now = datetime.now(KST)
        # low_tick_rate 기본 TTL 1분 동작 그대로
        assert ev.is_blacklisted("012800", now + timedelta(seconds=30)) is True
        assert ev.is_blacklisted("012800", now + timedelta(seconds=70)) is False
