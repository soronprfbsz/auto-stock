"""만기 판정이 KST 날짜 기준인지 검증 (라이브 회귀).

340570(티앤엘): 2026-07-24 08:30 KST 진입 → exit_due_at = 2026-07-30 08:30 KST
= 2026-07-29 23:30 UTC 로 저장. 만기 비교를 UTC 날짜(`due.date()`)로 하면 7/29 로
읽혀 **하루 일찍**(4거래일 보유) 청산됐다. 진입이 항상 08:30 KST 라 모든 포지션에
반복되는 계통 오차다.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from app.common.market.timezone import KST
from app.worker.trading.strategy.free_issue.engine import _is_matured

# 라이브 DB 실측값 (2026-07-30 08:30 KST 를 UTC 로 저장한 결과)
DUE_UTC = datetime(2026, 7, 29, 23, 30, 1, tzinfo=timezone.utc)


class TestIsMatured:
    def test_not_matured_on_day_before_kst_maturity(self):
        """만기 전날(7/29) 장마감에는 청산하지 않는다 — 라이브 조기청산 회귀."""
        now = datetime(2026, 7, 29, 15, 20, tzinfo=KST)
        assert not _is_matured(DUE_UTC, now)

    def test_matured_on_kst_maturity_date(self):
        """KST 만기일(7/30) 장마감에 청산한다."""
        now = datetime(2026, 7, 30, 15, 20, tzinfo=KST)
        assert _is_matured(DUE_UTC, now)

    def test_matured_after_maturity_date(self):
        """만기일을 넘겼으면(휴장·미체결 등) 즉시 청산 대상이다."""
        now = datetime(2026, 7, 31, 15, 20, tzinfo=KST)
        assert _is_matured(DUE_UTC, now)

    def test_kst_naive_due_is_treated_as_kst(self):
        """폴백 경로가 KST aware 값을 그대로 넘겨도 같은 판정이어야 한다."""
        due_kst = DUE_UTC.astimezone(KST)
        assert not _is_matured(due_kst, datetime(2026, 7, 29, 15, 20, tzinfo=KST))
        assert _is_matured(due_kst, datetime(2026, 7, 30, 15, 20, tzinfo=KST))

    def test_hold_period_is_five_trading_days(self):
        """진입일 포함 5거래일 보유 — 7/24 진입이면 7/30 청산."""
        entered = datetime(2026, 7, 24, 8, 30, tzinfo=KST)
        held = [
            d
            for i in range(7)
            if (d := entered + timedelta(days=i)).date() <= DUE_UTC.astimezone(KST).date() and d.weekday() < 5
        ]
        assert len(held) == 5
