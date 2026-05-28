"""entry_blackout_windows 가드 단위 테스트 (strategy-tuning.md §210).

14시 진입 -14,933 손실 데이터에 근거한 시간대 진입 차단. 보유 청산은 영향 없어야 하므로
여기서는 헬퍼(_is_entry_blackout)와 __init__ 파싱만 검증한다.
"""

from unittest.mock import MagicMock

from app.worker.trading.strategy.daytrading.engine import DayTradingEngine


def _make_engine(windows: dict) -> DayTradingEngine:
    """__init__ 통하지 않고 blackout 파싱만 재현한 가벼운 인스턴스.

    full __init__은 PortfolioManager 등 무거운 의존성을 갖는데, 본 테스트는 시간대 가드만
    검증하므로 __new__로 객체만 만들고 필수 필드를 직접 세팅한다.
    """
    eng = DayTradingEngine.__new__(DayTradingEngine)
    eng._entry_blackouts = []
    for w in windows.get("entry_blackout_windows", []) or []:
        try:
            sh, sm = w["start"].split(":")
            eh, em = w["end"].split(":")
            start = (int(sh), int(sm))
            end = (int(eh), int(em))
        except (KeyError, ValueError, TypeError, AttributeError):
            continue
        if (start[0] * 60 + start[1]) >= (end[0] * 60 + end[1]):
            continue
        eng._entry_blackouts.append((start, end))
    return eng


def to_min(h: int, m: int = 0) -> int:
    return h * 60 + m


class TestEntryBlackout:
    def test_empty_blackouts_passes_all_hours(self):
        eng = _make_engine({})
        for hh in (9, 10, 12, 13, 14, 15):
            assert eng._is_entry_blackout(to_min(hh)) is False

    def test_14h_blackout_blocks_14_to_15(self):
        """strategy-tuning.md §210: 14시 1시간 진입 차단."""
        eng = _make_engine({"entry_blackout_windows": [{"start": "14:00", "end": "15:00"}]})
        # 14:00, 14:30, 14:59 차단
        assert eng._is_entry_blackout(to_min(14, 0)) is True
        assert eng._is_entry_blackout(to_min(14, 30)) is True
        assert eng._is_entry_blackout(to_min(14, 59)) is True
        # 경계 외 통과 — 12·13·15시는 + 수익 시간대
        assert eng._is_entry_blackout(to_min(13, 59)) is False
        assert eng._is_entry_blackout(to_min(15, 0)) is False
        assert eng._is_entry_blackout(to_min(12, 30)) is False

    def test_multiple_blackouts_union(self):
        eng = _make_engine(
            {"entry_blackout_windows": [{"start": "11:30", "end": "12:30"}, {"start": "14:00", "end": "15:00"}]}
        )
        assert eng._is_entry_blackout(to_min(11, 45)) is True
        assert eng._is_entry_blackout(to_min(13, 0)) is False
        assert eng._is_entry_blackout(to_min(14, 30)) is True

    def test_invalid_specs_are_silently_skipped(self):
        """잘못된 키·역윈도우는 무시 — 운영 사고 방지."""
        eng = _make_engine(
            {
                "entry_blackout_windows": [
                    {"start": "15:00", "end": "14:00"},  # 역방향
                    {"start": "bad", "end": "14:00"},  # 파싱 실패
                    {"end": "15:00"},  # start 누락
                    {"start": "14:00", "end": "15:00"},  # 정상
                ]
            }
        )
        assert len(eng._entry_blackouts) == 1
        assert eng._is_entry_blackout(to_min(14, 30)) is True


class TestEntryBlackoutInit:
    """__init__ 흐름으로 파싱이 정확히 동작하는지 통합 검증."""

    def test_init_parses_entry_blackout_windows(self):
        cfg = {
            "strategy_type": "daytrading",
            "trading_windows": {
                "entry_blackout_windows": [{"start": "14:00", "end": "15:00"}],
            },
        }
        eng = DayTradingEngine(
            db=MagicMock(),
            redis_client=MagicMock(),
            strategy_config=cfg,
            order_gateway=MagicMock(),
        )
        assert eng._entry_blackouts == [((14, 0), (15, 0))]
        assert eng._is_entry_blackout(to_min(14, 30)) is True
        assert eng._is_entry_blackout(to_min(13, 0)) is False

    def test_init_default_is_no_blackout(self):
        """config 에 entry_blackout_windows 없으면 차단 없음 (하위호환)."""
        cfg = {"strategy_type": "daytrading"}
        eng = DayTradingEngine(
            db=MagicMock(),
            redis_client=MagicMock(),
            strategy_config=cfg,
            order_gateway=MagicMock(),
        )
        assert eng._entry_blackouts == []
        assert eng._is_entry_blackout(to_min(14, 30)) is False
