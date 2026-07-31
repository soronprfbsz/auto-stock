"""Stage 0 라벨링 — 유니버스 스냅샷의 당일 실현 경로.

`price_after_5m/10m` 은 인트라데이 보유(진입 ~ 14:00 익절마감/종가)를 대표하지
못한다. 라벨은 KIS 과거일 1분봉을 리플레이해 붙인다 — `price_history` 는 갭이
많아 경로 재구성에 부적합하고 (stock_code, recorded_at) 인덱스도 없다.
"""

import pytest

from app.external.kis.models import MinutePrice
from app.worker.trading.jobs.universe_labeler import compute_labels

# 손절 -2.2% 고정(라이브 daytrading). 라벨의 sl_touch 는 이 값을 쓴다.
_SL = -0.022


def _bar(hhmm: str, *, close: int, high: int | None = None, low: int | None = None) -> MinutePrice:
    return MinutePrice(
        time=f"{hhmm}00",
        close_price=close,
        open_price=close,
        high_price=high if high is not None else close,
        low_price=low if low is not None else close,
        volume=1000,
    )


class TestComputeLabels:
    def test_measures_forward_path_from_snapshot(self):
        bars = [
            _bar("0930", close=10_000),
            _bar("0931", close=10_300, high=10_400),  # MFE
            _bar("0932", close=9_800, low=9_700),  # MAE
            _bar("1400", close=10_100),
            _bar("1530", close=10_050),
        ]

        labels = compute_labels(bars, from_hhmm="0930", ref_price=10_000)

        assert labels is not None
        assert labels.mfe_pct == pytest.approx(0.04)
        assert labels.mae_pct == pytest.approx(-0.03)
        assert labels.ret_1400_pct == pytest.approx(0.01)
        assert labels.ret_close_pct == pytest.approx(0.005)
        assert labels.bars == 4  # 스냅샷 자신의 봉(0930)은 제외 — 아래 참조

    def test_excludes_the_snapshot_own_bar(self):
        """KIS 분봉 시각은 **봉의 시작 시각**이라, 스냅샷 시각의 봉은 관측 이전 구간을 품는다.

        09:33:47 에 관측했다면 09:33 봉의 고가/저가는 최대 47초가 이미 지나간 값이다.
        이걸 MFE/MAE 에 넣으면 오염량이 종목 변동성에 비례해 "변동성 큰 종목이 MFE 가
        높다"는 방향성 편향이 생기고, 랭킹 축을 검증하는 도구에서는 치명적이다.
        """
        bars = [
            _bar("0930", close=10_000, high=13_000, low=7_000),  # 관측 시점 봉 — 극값 제외돼야
            _bar("0931", close=10_100, high=10_150, low=9_950),
        ]

        labels = compute_labels(bars, from_hhmm="0930", ref_price=10_000)

        assert labels is not None
        assert labels.mfe_pct == pytest.approx(0.015)
        assert labels.mae_pct == pytest.approx(-0.005)
        assert labels.sl_touch is False
        assert labels.bars == 1

    def test_ignores_bars_before_snapshot(self):
        """스냅샷 이전 구간이 섞이면 '이미 지난 수익'을 라벨에 넣게 된다."""
        bars = [
            _bar("0900", close=9_000, high=12_000, low=8_000),  # 스냅샷 이전 — 무시돼야
            _bar("1000", close=10_000),
            _bar("1001", close=10_100, high=10_150),
        ]

        labels = compute_labels(bars, from_hhmm="1000", ref_price=10_000)

        assert labels is not None
        assert labels.mfe_pct == pytest.approx(0.015)
        assert labels.mae_pct == pytest.approx(0.01)
        assert labels.bars == 1

    def test_sl_touch_uses_low_not_close(self):
        """저가로 스치고 회복한 케이스 — 종가만 보면 손절 도달을 놓친다."""
        bars = [
            _bar("0930", close=10_000),
            _bar("0931", close=9_990, low=9_770),  # -2.3% 터치 후 회복
        ]

        labels = compute_labels(bars, from_hhmm="0930", ref_price=10_000)

        assert labels is not None
        assert labels.mae_pct <= _SL
        assert labels.sl_touch is True

    def test_no_sl_touch_when_shallow(self):
        bars = [_bar("0930", close=10_000), _bar("0931", close=9_900, low=9_800)]

        labels = compute_labels(bars, from_hhmm="0930", ref_price=10_000)

        assert labels is not None
        assert labels.sl_touch is False

    def test_snapshot_after_1400_has_no_1400_return(self):
        """14:00 익절마감 이후 스냅샷은 14:00 라벨이 존재할 수 없다 — 0 이 아니라 결측."""
        bars = [_bar("1430", close=10_000), _bar("1530", close=10_200)]

        labels = compute_labels(bars, from_hhmm="1430", ref_price=10_000)

        assert labels is not None
        assert labels.ret_1400_pct is None
        assert labels.ret_close_pct == pytest.approx(0.02)

    def test_returns_none_without_forward_bars(self):
        bars = [_bar("0930", close=10_000)]

        assert compute_labels(bars, from_hhmm="1500", ref_price=10_000) is None

    def test_returns_none_for_invalid_ref_price(self):
        bars = [_bar("0930", close=10_000)]

        assert compute_labels(bars, from_hhmm="0930", ref_price=0) is None

    def test_records_bar_reference_price_for_sanity(self):
        """순위 API 가격과 분봉 종가가 크게 다르면 스냅샷 시각 정합이 깨진 것 — 탐지용.

        기준은 스냅샷 **직전** 봉의 종가다. 스냅샷 시각의 봉을 쓰면 그 종가가
        HH:MM:59 라 관측보다 최대 59초 미래가 되고, 모멘텀 유니버스에선 그 드리프트가
        평균 양(+)이라 정합 진단 필드가 늘 양의 편향을 보인다.
        """
        bars = [_bar("0929", close=10_050), _bar("0930", close=10_400), _bar("0931", close=10_100)]

        labels = compute_labels(bars, from_hhmm="0930", ref_price=10_000)

        assert labels is not None
        assert labels.bar_ref_price == 10_050

    def test_skips_zero_priced_bars(self):
        """KIS 가 빈 봉을 0 으로 주는 경우가 있다 — MAE 가 -100% 로 오염되면 안 된다."""
        bars = [
            _bar("0930", close=10_000),
            MinutePrice(time="093100", close_price=0, open_price=0, high_price=0, low_price=0, volume=0),
            _bar("0932", close=10_100, low=9_950),
        ]

        labels = compute_labels(bars, from_hhmm="0930", ref_price=10_000)

        assert labels is not None
        assert labels.mae_pct == pytest.approx(-0.005)
