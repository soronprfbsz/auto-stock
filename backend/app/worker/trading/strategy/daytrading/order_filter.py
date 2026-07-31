"""데이트레이딩 주문 직전 진입 품질 필터

주문 실행 직전에 실시간 호가/거래대금/VWAP/분봉 모멘텀을 재확인한다.
"""

from datetime import datetime, timezone

import structlog

from app.common.market.upper_limit import is_near_upper_limit
from app.external.kis.domestic_stock import KisDomesticStock

logger = structlog.get_logger()


class DayTradingOrderFilter:
    """주문 직전 품질 게이트"""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._max_spread_pct: float = cfg.get("max_spread_pct", 0.01)
        self._max_pullback_pct: float = cfg.get("max_intraday_pullback_pct", 0.04)
        self._min_up_candles: int = cfg.get("min_recent_up_candles", 2)
        self._require_above_vwap: bool = cfg.get("require_above_vwap", True)
        # VWAP 위 버퍼 — 체결가가 VWAP×(1+버퍼) 초과여야 통과. require_above_vwap 가 라이브
        # 틱으로 평가돼 "순간 VWAP 위로 튄 틱 하나"로 진입(유한양행 000100, 봉종가는 VWAP 아래)이
        # 손실에 몰린 패턴 차단(2026-06-01 진입피처 백테스트). 0(기본)=버퍼 없음(기존 동작).
        self._min_above_vwap_pct: float = cfg.get("min_above_vwap_pct", 0.0)
        self._same_stock_cooldown_min: int = cfg.get("same_stock_loss_cooldown_min", 20)
        self._max_loss_per_stock: int = cfg.get("max_loss_per_stock_per_day", 2)
        # 상한가 근접 차단 — 한국 ±30% 제한 (당일매매는 상한가 부근 진입 시 추가 상승 여력 소멸).
        # TP_max=4.5% 기준 이론 상한 1.30/1.045−1 = 24.40%, 슬리피지 0.4%p 반영해 24%.
        # (스캘핑은 TP_max 가 작아 별도로 27%.)
        self._max_change_pct: float = cfg.get("max_change_pct", 0.24)
        # 진입 시점 과열 차단 — screening.max_change_rate 는 **스캔 시점 스냅샷**이라 후보
        # 통과 뒤 급등한 종목을 못 거른다(위 max_change_pct 는 상한가 근접 전용이라 24%).
        # 0 (기본) = 비활성. 근거가 약해 기본값을 켜지 않는다: +10% 초과 진입 실측은 4건뿐이고
        # 승 2 / 패 2, 합계 -13,995원인데 064260(-20,580) 한 건을 빼면 +6,585로 부호가 뒤집힌다.
        # 게다가 같은 저장소의 breakout 은 high_change_min 을 0.12로 **올려서** 이득을 봤다.
        # ORB 는 정의상 당일 강세를 요구하므로 과하게 조이면 진입이 굶는다 — 켤 때도
        # screening.max_change_rate(0.075) 보다 넉넉한 값을 쓸 것.
        self._max_entry_change_pct: float = cfg.get("max_entry_change_pct", 0.0)
        # 직전 5분 추세 게이트 — 매수 시점 직전 N분간 가격이 임계 이상 하락 중이면 진입 차단.
        # 운영 데이터(2026-05-04) 분석에서 한온시스템 직전 5분 -2.21% 하락 추세 중 진입 →
        # 즉시 -2.26% SL hit. "되돌림 진입" 신호가 추세 지속을 못 거름.
        # 0 (기본) = 비활성. 권장 -0.015 (-1.5%) — VWAP 되돌림 신호의 추세 검증용.
        self._min_pre5m_change_pct: float = cfg.get("min_pre5m_change_pct", 0.0)
        # 신선한 모멘텀 게이트 — 진입 직전 N분 안에 일중 신고가 갱신된 종목만 통과.
        # 운영 데이터(2026-05-04) 분석에서 LOSS 다수가 일중 변동 5~12% 거의 끝낸 후
        # 모멘텀 소진된 후반(직전 30분 변동 2.5~5.4%, 매수 후 hold 변동 1.7~3.2%)에
        # 진입한 패턴. 신고가가 N분 이전에 형성된 후 횡보 중인 "스테일" 종목 차단.
        # 0 (기본) = 비활성. 권장 45 — 30분(가설 근거)보다 살짝 느슨해 풀 보호.
        self._min_recent_high_window_min: int = cfg.get("min_recent_high_window_min", 0)

        # 종목별 손절 기록
        self._loss_times: dict[str, list[datetime]] = {}

    def record_loss(self, stock_code: str) -> None:
        """손절 발생 시 기록."""
        self._loss_times.setdefault(stock_code, []).append(datetime.now(timezone.utc))

    async def check(
        self,
        kis_stock: KisDomesticStock,
        stock_code: str,
        current_price: int,
        intraday_vwap: float,
        intraday_high: int,
        recent_up_candles: int,
        prev_close: float = 0.0,
        pre5m_change_pct: float | None = None,
        recent_high_is_fresh: bool | None = None,
        recent_candle_close: float | None = None,
    ) -> tuple[bool, str]:
        """진입 가능 여부를 반환한다. (통과 여부, 사유)

        pre5m_change_pct: 매수 시점 직전 5분간 가격 변화율 (예: -0.022 = -2.2%).
            None 이면 게이트 평가 skip. min_pre5m_change_pct=0 도 비활성.
        recent_high_is_fresh: 진입 직전 min_recent_high_window_min분 안에 일중 신고가가
            갱신되었는지 여부. None 이면 게이트 평가 skip (데이터 부족).
            min_recent_high_window_min=0 도 비활성.
        recent_candle_close: 직전 완성 1분봉 종가. VWAP 위 게이트를 이 값으로 평가해
            "순간 VWAP 위로 튄 틱 하나"로 진입하는 것을 막는다(유한양행 000100 사례).
            None 이면 current_price(라이브 틱)로 fallback (하위호환).
        """

        # 1. 동일 종목 재진입 제한
        losses = self._loss_times.get(stock_code, [])
        if len(losses) >= self._max_loss_per_stock:
            return False, f"당일 손절 {len(losses)}회>=max={self._max_loss_per_stock}회 재진입 금지"
        if losses:
            last_loss = losses[-1]
            elapsed_min = (datetime.now(timezone.utc) - last_loss).total_seconds() / 60
            if elapsed_min < self._same_stock_cooldown_min:
                return False, f"손실 후 쿨다운 elapsed={elapsed_min:.0f}분<min={self._same_stock_cooldown_min}분"

        # 1-b. 상한가 근접 차단 — 한국 ±30% 제한. prev_close 미제공(0)이면 skip.
        if prev_close > 0 and is_near_upper_limit(current_price, prev_close, threshold_pct=self._max_change_pct):
            change_pct = (current_price - prev_close) / prev_close * 100.0
            return False, f"near_upper_limit({change_pct:+.1f}%>=max={self._max_change_pct * 100:.0f}%)"

        # 1-c. 진입 시점 과열 차단 — 스캔 통과 후 급등분을 재확인한다. 상한만 보므로 하락
        # 종목은 이 게이트가 막지 않는다(하락 추세 차단은 min_pre5m_change_pct 몫).
        # prev_close 미제공(0)이면 skip — KIS 응답 결손으로 전량 차단되면 안 된다.
        if self._max_entry_change_pct > 0 and prev_close > 0:
            entry_change_pct = (current_price - prev_close) / prev_close
            if entry_change_pct > self._max_entry_change_pct:
                return False, (
                    f"진입 시점 과열 {entry_change_pct * 100:+.1f}%>max={self._max_entry_change_pct * 100:.1f}%"
                )

        # 2. VWAP 위 확인 — 직전 완성봉 종가 기준(틱 뻥튀기 차단), 미제공 시 현재가 fallback.
        if self._require_above_vwap and intraday_vwap > 0:
            ref_price = recent_candle_close if recent_candle_close is not None else current_price
            vwap_threshold = intraday_vwap * (1 + self._min_above_vwap_pct)
            if ref_price <= vwap_threshold:
                return False, (
                    f"VWAP 위 미달 ref={ref_price:.0f}<=vwap×(1+{self._min_above_vwap_pct * 100:.2f}%)"
                    f"={vwap_threshold:.0f}"
                )

        # 3. 고점 대비 눌림
        if intraday_high > 0:
            pullback = (intraday_high - current_price) / intraday_high
            if pullback > self._max_pullback_pct:
                return False, f"고점 대비 눌림 {pullback * 100:.2f}%>max={self._max_pullback_pct * 100:.1f}%"

        # 4. 분봉 모멘텀
        if recent_up_candles < self._min_up_candles:
            return False, f"최근 양봉 {recent_up_candles}<min={self._min_up_candles}"

        # 4-b. 직전 5분 모멘텀 — 음수 임계는 급락 추세 차단(기존), 양수 임계는 상승 모멘텀
        # 요구(2026-06-01 백테스트: win +1.04% vs loss +0.35%, 양수 모멘텀이 손익을 가름).
        # 0=비활성. pre5m_change_pct < 임계면 차단.
        if (
            self._min_pre5m_change_pct != 0
            and pre5m_change_pct is not None
            and pre5m_change_pct < self._min_pre5m_change_pct
        ):
            label = "하락 추세" if self._min_pre5m_change_pct < 0 else "모멘텀 부족"
            return False, (
                f"직전 5분 {label} {pre5m_change_pct * 100:.2f}%<min={self._min_pre5m_change_pct * 100:.2f}%"
            )

        # 4-c. 신선한 모멘텀 — 직전 N분 안에 신고가 갱신 없으면 차단 (스테일 종목)
        if self._min_recent_high_window_min > 0 and recent_high_is_fresh is False:
            return False, (f"스테일 모멘텀: 직전 {self._min_recent_high_window_min}분 신고가 미형성")

        # 5. 실시간 스프레드 재확인
        try:
            asking = await kis_stock.get_asking_price(stock_code)
            if asking.ask_prices and asking.bid_prices and asking.bid_prices[0] > 0:
                spread = (asking.ask_prices[0] - asking.bid_prices[0]) / asking.bid_prices[0]
                if spread > self._max_spread_pct:
                    return False, f"스프레드 {spread * 100:.2f}%>max={self._max_spread_pct * 100:.2f}%"
        except Exception as e:
            logger.warning("호가 조회 실패", stock_code=stock_code, error=str(e), strategy="daytrading")

        return True, ""

    def reset_daily(self) -> None:
        self._loss_times.clear()
