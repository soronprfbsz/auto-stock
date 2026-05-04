"""DayTradingExitManager 2026-05 개선 — 운영 데이터 분석 기반 3종 보완.

운영 데이터(2026-04-28~05-04 mock 9건) 분석 결과 매매조건의 3가지 약점 식별:
  - SL: narrower 정책 + ATR 결합으로 변동성 큰 종목 일시 후퇴 cut → 회복 못 잡음
    (#9 보성파워텍 SL hit -1.18% 후 +7.60% 폭등)
  - Partial: 단기 spike 가 tick eval 사이에 묻혀 미발동 → SL 까지 흘러감
  - Post-partial: VWAP 일시 dip 즉시 잔여 cut → 추가 모멘텀 못 잡음 (#8 에이치피오)

이 파일은 위 세 변경에 대한 회귀 테스트를 모은다.
"""

from datetime import datetime, timedelta, timezone

from app.worker.trading.strategy.daytrading.exit_manager import DayTradingExitManager


def _make_manager() -> DayTradingExitManager:
    return DayTradingExitManager(
        config={
            "stop_loss": {"is_enabled": True, "mode": "fixed", "pct": -0.022, "atr_multiplier": 2.0},
            "take_profit": {"is_enabled": True, "mode": "fixed", "pct": 0.045},
            "partial_take_profit": {
                "is_enabled": True,
                "levels": [{"pct": 0.025, "sell_ratio": 0.4}],
            },
            "fast_fail": {"is_enabled": False},
        }
    )


# ── SL: narrower → wider 정책 변경 ─────────────────────────────────────────


def test_sl_picks_wider_atr_when_atr_stop_lower():
    """ATR×2 가 -2.2% 보다 더 넓은(낮은 가격) 손절일 때 ATR 손절 채택.

    운영 데이터 #9 보성파워텍: 변동성 큰 종목이 일시 -1.18% 까지 빠졌다가 +7.60%
    폭등. ATR 기반 더 넓은 SL 이 채택됐어야 회복 기회 확보.
    """
    mgr = _make_manager()
    code = "000001"
    mgr.record_entry(code, 10000)

    # ATR=200 → atr_stop = 10000 - 200*2 = 9600 (-4%) 로 -2.2% (9780) 보다 넓음
    # 현재가 9700: -2.2% (≤ 9780) 도달했으나 ATR 손절 9600 미달 → SL 미발동
    sig = mgr.check_exit(code, current_price=9700, buy_price=10000, atr=200.0)
    assert sig is None, f"wider 정책이면 -2.2%만 도달해도 미발동, got {sig.reason if sig else None}"

    # 9590 (-4.1%) — ATR 손절 9600 도 통과 → SL 발동
    sig2 = mgr.check_exit(code, current_price=9590, buy_price=10000, atr=200.0)
    assert sig2 is not None and sig2.reason == "stop_loss"


def test_sl_picks_wider_fixed_when_fixed_lower():
    """ATR 가 작아 ATR×2 손절이 -2.2% 보다 좁으면 -2.2% 채택 (대칭 검증).

    저변동성 종목: ATR=50 → atr_stop = 10000 - 100 = 9900 (-1%, 더 좁음)
    → wider 정책으로 -2.2% (9780) 채택.
    """
    mgr = _make_manager()
    code = "000002"
    mgr.record_entry(code, 10000)

    # 9850 (-1.5%) — ATR 손절 9900 보다 낮으나 -2.2% (9780) 미도달 → 미발동
    sig = mgr.check_exit(code, current_price=9850, buy_price=10000, atr=50.0)
    assert sig is None

    # 9770 (-2.3%) — -2.2% 통과 → SL 발동
    sig2 = mgr.check_exit(code, current_price=9770, buy_price=10000, atr=50.0)
    assert sig2 is not None and sig2.reason == "stop_loss"


# ── Partial TP: latched trigger (high tracking) ────────────────────────────


def test_partial_latched_fires_after_spike_pullback():
    """max_pnl 이 +2.5% 도달했다가 +1.5% 로 retracement 됐을 때도 partial 발동.

    운영 데이터 #9: hold_max +3.69% 까지 갔으나 partial 미발동 → SL hit. 짧은
    spike 가 tick eval 사이에 묻힌 것으로 추정. max 추적으로 다음 eval 에서 잡음.
    """
    mgr = _make_manager()
    code = "000001"
    mgr.record_entry(code, 10000)

    # 1차 호출: pnl +2.6% → max 갱신 + direct partial 발동
    # (테스트는 latched 만 보이게 직접 max 만 주입한 새 manager 로)
    mgr2 = _make_manager()
    code2 = "000002"
    mgr2.record_entry(code2, 10000)
    # max 만 갱신 (eval 사이에 묻힌 spike 시뮬레이션)
    mgr2._max_pnl_pct[code2] = 0.0369  # +3.69% 였다가
    # 다음 eval 에선 +1.5% — direct 미달 (0.025 > 0.015) 이지만 latched 발동해야
    sig = mgr2.check_exit(code2, current_price=10150, buy_price=10000)
    assert sig is not None
    assert sig.reason == "partial_tp"
    assert sig.sell_ratio == 0.4


def test_partial_latched_does_not_fire_on_loss():
    """max +2.5% 후 음수권 으로 떨어지면 latched partial 발동 안 함 (SL 분기로 흐름).

    손실권 으로 떨어진 상태에서 굳이 partial 매도하지 않도록 보호.
    """
    mgr = _make_manager()
    code = "000001"
    mgr.record_entry(code, 10000)
    mgr._max_pnl_pct[code] = 0.030  # 한때 +3% 봤음

    # 현재 -0.5% (손실권) → latched 미발동
    sig = mgr.check_exit(code, current_price=9950, buy_price=10000)
    assert sig is None


def test_partial_direct_still_works():
    """direct trigger (현재 pnl >= +2.5%) 는 max 추적과 무관하게 즉시 발동 (회귀 방어)."""
    mgr = _make_manager()
    code = "000001"
    mgr.record_entry(code, 10000)
    sig = mgr.check_exit(code, current_price=10300, buy_price=10000)
    assert sig is not None
    assert sig.reason == "partial_tp"
    assert sig.sell_ratio == 0.4


# ── post_partial_exit: 확인봉 2개 적용 ───────────────────────────────────


def _setup_partial_done(mgr: DayTradingExitManager, code: str, buy_time: datetime) -> None:
    """partial_done=True 상태 세팅 + 최근 저점 기록."""
    mgr.record_entry(code, 10000)
    mgr._entry_times[code] = buy_time
    mgr._mark_partial_done(code)
    mgr.update_candle_low(code, [10100, 10120, 10110])  # recent_low = 10100


def test_post_partial_exit_does_not_fire_on_first_dip():
    """잔여 청산이 첫 분봉 dip 에서 즉시 발동하지 않음 (confirm 1회만 카운트).

    운영 데이터 #8 에이치피오: hold_max +3.80% → partial 후 일시 VWAP dip 에서
    잔여 cut → +2.17% 추가 상승 놓침. confirm 2개 분봉 정책으로 방어.

    시나리오: VWAP=10080, recent_low=10100, 현재가=10090 — VWAP 위 + 저점 아래.
    main vwap_exit (price<VWAP 필요) 발동 안 함, post_partial (OR 조건) 만 진입.
    """
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 5, 4, 4, 0, 0, tzinfo=timezone.utc)
    _setup_partial_done(mgr, code, buy_time)

    # 분 1: VWAP 위 + 저점 아래 (post_partial 경로) → confirm=1, 미발동
    sig1 = mgr.check_exit(
        code,
        current_price=10090,
        buy_price=10000,
        intraday_vwap=10080,
        now=buy_time + timedelta(minutes=10),
    )
    assert sig1 is None
    assert mgr._post_partial_confirm_count[code] == 1


def test_post_partial_exit_fires_after_two_distinct_minutes():
    """분 1 + 분 2 모두 조건 충족 → 잔여 청산 발동.

    main vwap_exit 가 발동하지 않는 시나리오 (VWAP 위 + 저점 아래) 에서 post_partial
    경로만 평가되도록 구성.
    """
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 5, 4, 4, 0, 0, tzinfo=timezone.utc)
    _setup_partial_done(mgr, code, buy_time)

    sig1 = mgr.check_exit(
        code,
        current_price=10090,
        buy_price=10000,
        intraday_vwap=10080,
        now=buy_time + timedelta(minutes=10),
    )
    sig2 = mgr.check_exit(
        code,
        current_price=10085,
        buy_price=10000,
        intraday_vwap=10080,
        now=buy_time + timedelta(minutes=11),
    )
    assert sig1 is None
    assert sig2 is not None and sig2.reason == "post_partial_exit"


def test_post_partial_exit_resets_when_recovered():
    """잔여 보유 중 VWAP+저점 위로 복귀 시 confirm 리셋 — 일시 dip 에서 다시 진입 가능."""
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 5, 4, 4, 0, 0, tzinfo=timezone.utc)
    _setup_partial_done(mgr, code, buy_time)

    # 분 1: VWAP 위 + 저점 아래 (post_partial 경로) → confirm=1
    mgr.check_exit(
        code,
        current_price=10090,
        buy_price=10000,
        intraday_vwap=10080,
        now=buy_time + timedelta(minutes=10),
    )
    assert mgr._post_partial_confirm_count[code] == 1

    # 분 2: VWAP 위로 복귀 → 리셋
    mgr.check_exit(
        code,
        current_price=10110,
        buy_price=10000,
        intraday_vwap=10090,
        now=buy_time + timedelta(minutes=11),
    )
    assert mgr._post_partial_confirm_count.get(code, 0) == 0


def test_post_partial_exit_same_minute_multiple_ticks_no_double_count():
    """같은 분 내 여러 tick 호출은 confirm 1만 carry (main vwap_exit 와 동일 정책).

    시나리오: VWAP=10080, recent_low=10100, 현재가=10090 — post_partial 경로만 진입.
    """
    mgr = _make_manager()
    code = "000001"
    buy_time = datetime(2026, 5, 4, 4, 0, 0, tzinfo=timezone.utc)
    _setup_partial_done(mgr, code, buy_time)

    base = buy_time + timedelta(minutes=10)
    sigs = [
        mgr.check_exit(
            code,
            current_price=10090,
            buy_price=10000,
            intraday_vwap=10080,
            now=base + timedelta(seconds=s),
        )
        for s in (0, 5, 10, 30)
    ]
    assert all(s is None for s in sigs)
    assert mgr._post_partial_confirm_count[code] == 1
