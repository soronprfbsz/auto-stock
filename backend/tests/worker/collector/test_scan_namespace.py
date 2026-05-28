"""스캘핑 스크리닝 네임스페이스 정합성 회귀 테스트.

분석>스크리닝>실시간 화면은 scan_log.strategy_type 으로 카드를 그린다.
collector(생산자)가 scan_log 에 쓰는 strategy_type, scalping_vwap 엔진(소비자)이 읽는
strategy_type, 실시간 펀넬 화이트리스트(REALTIME_STRATEGIES)가 모두 같은 값이어야
카드가 노출된다. 셋 중 하나라도 어긋나면 "스크리닝 안 됨" 으로 오인된다.

2026-05-28 회귀: collector 가 "scalping" 으로 쓰는데 화이트리스트는 "scalping_vwap" 을
찾아 카드가 사라졌다 (production scan_log 619건 "scalping" / 0건 "scalping_vwap").
"""

from app.domains.scan_log.routers import REALTIME_STRATEGIES
from app.worker.collector.collector import SCALPING_SCAN_STRATEGY_TYPE
from app.worker.trading.strategy.scalping_vwap.engine import ScalpingVwapEngine


def test_scalping_scan_namespace_matches_engine_and_funnel() -> None:
    # 생산자(collector) == 소비자(scalping_vwap 엔진) strategy_type
    assert SCALPING_SCAN_STRATEGY_TYPE == ScalpingVwapEngine.DEFAULT_STRATEGY_TYPE
    # 실시간 펀넬 화이트리스트에 포함 → 분석>스크리닝>실시간 카드 표시
    assert SCALPING_SCAN_STRATEGY_TYPE in REALTIME_STRATEGIES
