"""Stage 0 계측 — 스캔 유니버스 전수 스냅샷의 피처 스키마.

**왜 후보(candidate)가 아니라 유니버스 전수인가.** 2026-07-31 실측에서 daytrading
퍼널에는 후보를 줄 세우는 랭킹 축이 하나도 없었다(scan_detail.score 118,212행 전부
NULL, 유일한 순위는 거래대금 정렬). 게이트는 전부 pass/fail 이진 판정이고 진입은
틱 선착순이라, 어떤 분석을 돌려도 산출물이 "무엇을 뺐어야 했나"(negative filter)로만
나온다. 반면 후보 풀 안에는 매 거래일 오르는 종목이 존재했다(61/61일 일별 best 양수,
상위 10% +2~3%) — 유니버스가 아니라 선별의 문제다.

통과분만 기록하면 '이미 걸러진 것들끼리'만 비교하게 돼 횡단면 랭킹을 검증할 수 없다.
그래서 게이트 판정과 무관하게 순위 API 가 준 전 종목을 같은 스키마로 남긴다.

**이 모듈은 매매 판단에 관여하지 않는다.** 여기서 만든 context 는 scan_detail 의
`universe_snapshot` phase 로만 기록되고, 실현 라벨은 장 마감 후
`worker/trading/jobs/universe_labeler.py` 가 채운다.

피처 목록은 분석 착수 전에 고정한다(docs/strategy-tuning.md 사전 등록 규약).
사후에 피처를 추가하면 같은 데이터에서 임계값을 찾는 과적합이 된다 — 새 **정보원**
(공시·수급 등)일 때만 버전을 올려 추가한다.
"""

import math
from dataclasses import dataclass
from datetime import datetime

# 스키마 버전 — 피처 추가·의미 변경 시 올린다. 분석은 이 값으로 세대를 가른다.
SNAPSHOT_SCHEMA_VERSION = 1

# scan_detail.phase 값. 파이프라인 phase 가 아니라 계측 전용이라 UI 조회에서 제외된다.
SNAPSHOT_PHASE = "universe_snapshot"

_MARKET_OPEN_MIN = 9 * 60


@dataclass
class UniverseObservation:
    """스캔 유니버스 한 종목의 게이트 판정 스냅샷.

    `gate` 는 이 종목이 어디서 멈췄는지다:
      passed | already_held | blocked | derivative_etf | change_rate
      | volume_ratio | trading_value | spread | error | unevaluated

    기본값이 `unevaluated` 인 것은 안전장치다 — 나중에 게이트를 하나 더 추가하면서
    `obs.gate=` 를 빠뜨리면, 기본값이 `passed` 일 경우 **거부된 종목이 조용히 통과로
    집계**돼 IC 분석 모집단이 오염되고 로그에도 안 남는다. `passed` 는 후보 확정
    시점에 명시적으로만 찍힌다.

    `trading_value`·`spread_pct` 는 밴드를 통과해 가격·호가 조회까지 간 종목만
    값이 있다. 스냅샷을 위해 API 를 추가로 부르지 않는다(추가 호출 0 원칙).
    """

    stock_code: str
    stock_name: str
    current_price: int
    change_rate: float
    universe: str
    universe_rank: int
    gate: str
    volume_ratio: float | None = None
    trading_value: int | None = None
    spread_pct: float | None = None
    # 순위 API 원자료. `volume_ratio` 는 파생값(시간보정 배율)이고 결측도 잦아,
    # 원자료가 없으면 나중에 다른 정규화를 시도할 수 없다 — 비용 0이라 함께 남긴다.
    volume: int | None = None
    prev_volume: int | None = None


def minutes_since_open(now: datetime) -> int:
    """장 시작(09:00) 이후 경과 분. 장 전 스캔이면 음수.

    같은 날이라도 종목마다 유니버스 진입 시각이 달라 forward 구간 길이가 다르다.
    횡단면 IC 분석에서 이 값을 통제하거나 첫 스캔으로 한정하기 위해 기록한다.
    """
    return now.hour * 60 + now.minute - _MARKET_OPEN_MIN


def round_number_gap_pct(price: int) -> float | None:
    """바로 위 어림수까지 남은 거리를 **어림수 간격 대비 비율**로 (∈ [0, 1)).

    급등 종목이 어림수에 도달·초과하면 기존 보유자의 처분 트리거로 작동해 장중
    변동성이 오르고 당일 수익률이 음(-)이라는 KRX 실증(우민철·김명애 2025)을
    사후 검정하기 위한 피처. **게이트가 아니라 랭킹 후보 피처로만 쓴다** — 검증
    전에 게이트로 걸면 월 5.6건인 진입을 더 줄여 영구 검증 불능이 된다.

    분모가 `price` 면 값이 `그리드/가격` 에 지배당해 **어림수 근접도가 아니라
    가격 자릿수의 프록시**가 된다(라이브 유니버스 59종목 실측: 중앙 0.232인데
    90원 종목은 10.11, 29%가 0.5 초과). 그러면 횡단면 rank 가 사실상 가격대
    순위라 원 가설이 검정되지 않는다. 그래서 그리드를 가격 자릿수에 맞춰
    스케일-프리로 잡고(`10^floor(log10(price))`), 그 간격으로 정규화한다.

    한국 저가주(1,000원 미만)까지 담기 위해 원 논문의 고정 1천/1만/10만 그리드
    대신 자릿수 그리드를 쓴다 — 1,000원 이상 구간에서는 둘이 일치한다.

    None = 가격 결측(0 을 반환하면 "어림수에 도달"이라는 가짜 신호가 된다).
    """
    if price <= 0:
        return None
    grid = 10 ** int(math.log10(price))
    next_level = -(-price // grid) * grid  # ceil division
    return (next_level - price) / grid


def build_snapshot_context(
    obs: UniverseObservation,
    *,
    snapshot_min: int,
    kospi_change_rate: float | None,
    disclosure_rcept_dt: str | None,
    disclosure_event_type: str | None,
    disclosure_source: str | None = None,
) -> dict[str, object]:
    """scan_detail.context 에 실을 피처 벡터.

    결측은 0 이 아니라 None 으로 남긴다 — 0 으로 채우면 지표 분석에 가짜 클러스터가
    생긴다(volume_ratio 판정불가를 0.0 으로 채웠다가 급등주 유니버스가 통째로
    탈락한 2026-07-30 전례).
    """
    return {
        "v": SNAPSHOT_SCHEMA_VERSION,
        # 게이트 판정 — 어디서 멈췄나
        "gate": obs.gate,
        "universe": obs.universe,
        "universe_rank": obs.universe_rank,
        # 스크리닝 피처 (전 종목 공통)
        "change_rate": obs.change_rate,
        "volume_ratio": obs.volume_ratio,
        "volume": obs.volume,
        "prev_volume": obs.prev_volume,
        # trading_value·spread_pct 는 밴드를 통과해 가격·호가 조회까지 간 종목만 값이
        # 있다(전 종목 공통 아님) — 결측 자체가 게이트 정보라 gate 와 함께 읽을 것.
        "trading_value": obs.trading_value,
        "spread_pct": obs.spread_pct,
        "round_gap_pct": round_number_gap_pct(obs.current_price),
        # 관측 시점 — 종목마다 forward 구간 길이가 달라 통제 변수로 필요
        "snapshot_min": snapshot_min,
        # 시장 상태 (종목 간 상수 — 횡단면 IC 로는 검증 불가, 시계열 조건부 분석용)
        "kospi_change_rate": kospi_change_rate,
        # 가격 밖 정보원 — free_issue 가 검증한 유일한 양(+) 엣지의 축.
        # ⚠ `disclosure` 테이블에는 타 전략 스캐너가 남긴 마커도 섞여 있다
        # (`breakout_251340_20260729` 형태, 전기간 2,472행 중 203행). 그걸 세면
        # "다른 가격기반 스크리너도 이 종목을 골랐다"는 뜻이 돼 **정보원의 정반대**가
        # 되므로, 조회 단계에서 14자리 실제 DART 접수번호만 남긴다. `disclosure_source`
        # 는 그 필터가 의도대로 작동했는지 사후 확인용.
        "has_disclosure": disclosure_rcept_dt is not None,
        "disclosure_rcept_dt": disclosure_rcept_dt,
        "disclosure_event_type": disclosure_event_type,
        "disclosure_source": disclosure_source,
    }
