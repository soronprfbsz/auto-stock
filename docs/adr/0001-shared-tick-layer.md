# ADR 0001 — 틱 전략 공유 레이어 추출

- 상태: **Accepted (계획)** — 구현은 다음 세션(`docs/plans/2026-05-27-scalping-vwap-refactor.md`)
- 날짜: 2026-05-27

## Context

틱 전략(스캘핑류)이 단일 `strategy/scalping/` 엔진(`TradingEngine`)에 **config로 얹히는** 구조였다. `scalping`·`scalping_morning`이 같은 엔진을 공유하고, 차이는 config 키와 `tick_evaluator.py`에 누적된 config-gated 분기(`vwap_reversion_enabled`·`max_entry_hhmm`·`range_bottom_threshold` 등)로만 표현됐다. 결과:

- 한 폴더에 틱 머신(window·orderbook·exit·circuit_breaker·event-loop) + 사전 게이트 + 여러 전략의 진입 로직이 뒤섞여 가독성이 낮다.
- 신규 틱 전략을 추가할수록 `tick_evaluator`에 분기 플래그가 쌓인다.
- `scalping/candle.py`·`scalping/indicators/`는 사실상 공유 유틸인데(daytrading·swing이 import) scalping 폴더 안에 있어 소속이 잘못됐다.

사용자 목표: **전략당 하나의 폴더로 분리(공통 코드는 모듈화 유지)해 가독성을 높인다.** 동시에 구 `scalping`·`scalping_morning`을 제거하고 신규 `scalping_vwap`(오전 VWAP 회귀 5분)을 유일 틱 스캘핑 전략으로 둔다.

## Decision

틱 처리 기반을 **공유 틱 레이어**로 추출하고, 각 틱 전략은 자기 폴더에 **진입 평가 + 청산 설정 + 얇은 엔진**만 둔다.

- 틱 머신·사전 게이트·이벤트 루프 → 공유 레이어(`strategy/_shared/tick/` 제안; 최종 경로는 plan에서 확정).
- `candle.py`·`indicators/` → `strategy/_shared/`로 이동(공유 유틸 제자리화), 기존 import 경로(daytrading·swing) 갱신.
- 각 틱 전략 폴더(예 `strategy/scalping_vwap/`) = 전략 고유 진입 평가 + 청산 파라미터 + 공유 레이어를 와이어링하는 얇은 엔진.
- `tick_evaluator`의 config-gated 분기(scalping_morning용)는 제거하고, 전략 고유 로직은 해당 전략 폴더에서 깔끔히 재구현.

## Alternatives considered

1. **최소 리네임** — `scalping/`을 `scalping_vwap/`으로 리네임하고 틱 머신을 그대로 동거. 변경 최소·리스크 최소지만 "전략당 폴더 + 공통 분리" 목표 미달, 향후 틱 전략 추가 시 다시 뒤섞임.
2. **전략별 엔진 복제** — 각 틱 전략이 틱 머신을 자체 보유. 분리는 되나 대량 중복·유지보수 악화.
3. **(채택) 공유 틱 레이어** — 공통은 한 곳, 전략은 얇게. 초기 리팩터 비용이 크지만 이후 틱 전략 추가가 폴더 하나로 끝난다. 이번 세션 내내 틱 전략을 반복 생성한 패턴상 추가가 계속될 가능성이 높아 정당화된다.

## Consequences

- (+) 전략별 가독성↑, 신규 틱 전략 추가 용이, 진입/청산 로직 단위 테스트 용이.
- (+) `candle`/`indicators` 소속 정상화.
- (−) **라이브 매매 틱 엔진을 건드리는 일회성 리팩터** — 회귀 위험. 기존 테스트(특히 scalping·daytrading) 전부 통과 + 신규 전략 단위 테스트로 완화. 단계별(plan의 Phase) 진행.
- daytrading은 이미 독립 엔진이라 직접 영향 없으나, `candle`/`indicators` import 경로는 갱신 필요. 향후 공유 틱 레이어로 수렴할지는 별도 판단(이번 범위 밖).
