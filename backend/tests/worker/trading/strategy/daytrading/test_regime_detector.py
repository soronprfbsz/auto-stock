"""RegimeDetector — 지수 조회 경로 복구 + 폭락 차단은 명시적 비활성 (2026-07-31).

이 detector 는 **한 번도 작동한 적이 없었다**. `market_crash_threshold=-0.015` 가
설정돼 있는데 `get_price("0001")` 이 주식 TR(`fid_cond_mrkt_div_code="J"`)이라
지수 코드에 대해 에러 없이 빈 응답을 주고, 등락률이 항상 0.0 으로 계산돼
`0.0 < -0.015` 가 영원히 거짓이었다. 실증: scan_log 3,524건 중 regime_blocked **0건**.

**그렇다고 그대로 켜지는 않는다.** 2026-07-31 실측:
  - 현 레짐에서 -1.5% 는 꼬리가 아니다 — 거래일의 23%(장중 저가 기준 42%)가 해당.
    켜면 서킷브레이커가 아니라 상시 정지 스위치가 된다.
  - 차단의 손익 효과는 순열검정 **p=0.42**(-5% 문턱도 p=0.378)로 무작위 가지치기와
    구별되지 않는다. 독립 표본이 포지션 4개(꼬리는 2개)뿐이다.
  - 마지막 정당화였던 "폭락일엔 손절이 무너진다"는 직접 측정으로 **반증**됐다 —
    폭락일 최악 체결 -2.21% vs 정상일 -2.47%, 최악 8건이 전부 비폭락일.
  - 손실의 95%는 오히려 KOSPI **급등일**(+3.26%/+17.91%/+5.20%)에 났다.

그래서 계약은 이렇게 고정한다: **지수 값은 실제 값으로 받되(관측 가능해짐),
차단은 `crash_block_enabled` 로만 켜지고 기본값은 False.**

detector 는 I/O 를 하지 않는다. 지수를 직접 조회하면 "같은 시장 사실을 두 코드가
서로 다른 API 로 각자 구하는" 이번 버그의 구조가 그대로 남는다(엔진은 이미 업종 TR 로
올바르게 조회하고 있었다). 값은 호출자가 주입한다.
"""

import pytest

from app.worker.trading.strategy.daytrading.regime_detector import RegimeDetector


def _detector(**cfg) -> RegimeDetector:
    base = {"market_crash_threshold": -0.015}
    base.update(cfg)
    return RegimeDetector(base)


class TestCrashBlockDisabledByDefault:
    @pytest.mark.asyncio
    async def test_does_not_block_even_on_extreme_crash(self):
        """★핵심 계약 — 기본값은 차단하지 않는다. 근거 없이 매매를 바꾸지 않기 위함."""
        d = _detector()

        blocked = await d.update(index_change_rate=-0.20, scan_passed_count=5)

        assert blocked is False
        assert d.is_blocked is False

    @pytest.mark.asyncio
    async def test_records_index_rate_even_when_disabled(self):
        """차단은 안 하되 값은 보여야 한다 — 죽은 게이트가 다시 숨지 않게."""
        d = _detector()

        await d.update(index_change_rate=-0.20, scan_passed_count=5)

        assert d.last_index_change_rate == pytest.approx(-0.20)


class TestCrashBlockWhenEnabled:
    @pytest.mark.asyncio
    async def test_blocks_below_threshold(self):
        d = _detector(crash_block_enabled=True)

        assert await d.update(index_change_rate=-0.02, scan_passed_count=5) is True

    @pytest.mark.asyncio
    async def test_does_not_block_at_or_above_threshold(self):
        """경계: -0.015 는 '미만'이 아니므로 차단하지 않는다."""
        d = _detector(crash_block_enabled=True)

        assert await d.update(index_change_rate=-0.015, scan_passed_count=5) is False
        assert await d.update(index_change_rate=-0.01, scan_passed_count=5) is False

    @pytest.mark.asyncio
    async def test_unblocks_when_index_recovers(self):
        """차단은 sticky 하지 않다 — 지수가 회복하면 같은 날에도 풀린다."""
        d = _detector(crash_block_enabled=True)
        await d.update(index_change_rate=-0.02, scan_passed_count=5)

        assert await d.update(index_change_rate=-0.005, scan_passed_count=5) is False


class TestFailOpen:
    @pytest.mark.asyncio
    async def test_missing_index_does_not_block(self):
        """지수 조회 실패(None)는 차단하지 않는다 — fail-open 계약을 못박는다.

        조회가 죽었을 때 매매까지 멈추는 것보다 낫다고 판단한 것이며, 대신 호출부가
        경고 로그를 남겨 '조용히 죽는' 상태가 되지 않게 한다.
        """
        d = _detector(crash_block_enabled=True)

        assert await d.update(index_change_rate=None, scan_passed_count=0) is False
        assert d.last_index_change_rate is None


class TestDailyReset:
    @pytest.mark.asyncio
    async def test_reset_clears_block_and_index(self):
        d = _detector(crash_block_enabled=True)
        await d.update(index_change_rate=-0.05, scan_passed_count=0)
        assert d.is_blocked is True

        d.reset_daily()

        assert d.is_blocked is False
        assert d.last_index_change_rate is None


class TestNoIndexIo:
    def test_update_takes_the_rate_instead_of_a_kis_client(self):
        """detector 가 스스로 지수를 조회하면 이번 버그의 구조가 그대로 남는다.

        (엔진은 이미 업종 TR 로 올바르게 조회하고 있었다 — 두 경로가 갈린 것이 원인.)
        """
        import inspect

        params = list(inspect.signature(RegimeDetector.update).parameters)

        assert params == ["self", "index_change_rate", "scan_passed_count"]

    @pytest.mark.asyncio
    async def test_dead_sideways_config_keys_are_no_longer_read(self):
        """횡보 분기는 `min_active_stocks=0` 이라 구조적으로 발동 불가였다.

        남겨두면 나중에 누가 min_active_stocks 를 올렸을 때 "후보 0건이면 차단"이라는
        동어반복 게이트로 되살아난다. 되살리려면 별도 근거가 필요한 신규 게이트다.
        여기서는 그 키들을 차단이 나올 법한 값으로 줘도 무시되는지 본다.
        """
        d = RegimeDetector({"index_flat_threshold": 1.0, "min_active_stocks": 99})

        blocked = await d.update(index_change_rate=0.0, scan_passed_count=0)

        assert blocked is False
