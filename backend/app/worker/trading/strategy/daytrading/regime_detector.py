"""레짐 감지기 — 시장 폭락 시 신규 진입 차단 (기본 비활성).

**이 게이트는 2026-07-31 까지 한 번도 작동한 적이 없다.** `market_crash_threshold`
가 설정돼 있었지만 `get_price("0001")` 이 주식 TR(`fid_cond_mrkt_div_code="J"`)이라
지수 코드에 대해 에러 없이 빈 응답을 주고, 등락률이 항상 0.0 으로 계산돼
`0.0 < -0.015` 가 영원히 거짓이었다(scan_log 3,524건 중 `regime_blocked` 0건).

지수 조회 경로는 고쳤지만 **차단은 켜지 않았다**. 2026-07-31 실측 근거:
  - 현 레짐에서 -1.5% 는 꼬리가 아니다 — 거래일의 23%(장중 저가 기준 42%)가 해당해
    서킷브레이커가 아니라 상시 정지 스위치가 된다.
  - 차단의 손익 효과는 순열검정 **p=0.42**(-5% 문턱도 p=0.378)로 무작위 가지치기와
    구별되지 않는다. 독립 표본이 포지션 4개(꼬리 2개)뿐이다.
  - 마지막 정당화였던 "폭락일엔 손절이 무너진다"는 직접 측정으로 반증됐다 —
    폭락일 최악 체결 -2.21% vs 정상일 -2.47%, 최악 8건이 전부 비폭락일.
  - 손실의 95%는 오히려 KOSPI **급등일**(+3.26%/+17.91%/+5.20%)에 났다.
  → 켜려면 반사실 근거를 먼저 만들 것. 지금은 값만 기록해 그 근거를 쌓는다.

**detector 는 I/O 를 하지 않는다.** 스스로 지수를 조회하면 "같은 시장 사실을 두 코드가
서로 다른 API 로 각자 구한다"는 이번 버그의 구조가 그대로 남는다. 값은 호출자가
업종 TR(`get_index_change_rate`)로 한 번 구해 주입한다.

기존의 '횡보장' 분기는 삭제했다. `min_active_stocks=0` 이라 두 번째 신호
(`len(candidates) < 0`)가 영영 참이 될 수 없어 구조적으로 발동 불가였고, 남겨두면
나중에 그 값을 올렸을 때 "후보 0건이면 차단"이라는 동어반복 게이트로 되살아난다.
"""

import structlog

logger = structlog.get_logger()


class RegimeDetector:
    """KOSPI 등락률로 신규 진입 차단 여부를 판단한다 (차단 기본 비활성)."""

    def __init__(self, config: dict | None = None) -> None:
        cfg = config or {}
        self._market_crash_threshold: float = cfg.get("market_crash_threshold", -0.015)
        # 근거가 생기기 전까지 켜지 않는다. config 에 키가 없으면 False.
        self._crash_block_enabled: bool = bool(cfg.get("crash_block_enabled", False))
        self._is_blocked: bool = False
        self._last_index_change_rate: float | None = None

    @property
    def is_blocked(self) -> bool:
        return self._is_blocked

    @property
    def last_index_change_rate(self) -> float | None:
        """마지막 `update` 에 주입된 지수 등락률(비율). None = 조회 실패."""
        return self._last_index_change_rate

    async def update(self, index_change_rate: float | None, scan_passed_count: int) -> bool:
        """레짐 상태를 갱신하고 신규 진입 차단 여부를 반환한다.

        index_change_rate: KOSPI 전일 대비 등락률(비율, 부호 보존). None = 조회 실패.
        scan_passed_count: 관측용으로만 받는다(차단 판단에 쓰지 않음 — 위 docstring 참조).

        차단은 sticky 하지 않다 — 지수가 회복하면 같은 날에도 풀린다.
        """
        self._last_index_change_rate = index_change_rate

        # 지수를 못 구하면 차단하지 않는다(fail-open). 조회가 죽었을 때 매매까지
        # 멈추는 것보다 낫다고 판단한 것이며, 대신 호출부가 경고를 남겨
        # '조용히 죽은 게이트'가 다시 생기지 않게 한다.
        blocked = (
            self._crash_block_enabled
            and index_change_rate is not None
            and index_change_rate < self._market_crash_threshold
        )

        if blocked and not self._is_blocked:
            logger.warning(
                "시장 폭락 감지 — 신규 진입 차단",
                kospi_change=f"{index_change_rate:.2%}",
                threshold=f"{self._market_crash_threshold:.2%}",
                scan_passed=scan_passed_count,
                strategy="daytrading",
            )
        elif self._is_blocked and not blocked:
            logger.info("시장 폭락 해제 — 신규 진입 허용", strategy="daytrading")

        self._is_blocked = blocked
        return blocked

    def reset_daily(self) -> None:
        self._is_blocked = False
        self._last_index_change_rate = None
