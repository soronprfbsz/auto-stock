# new-scalping 발굴/카운터팩추얼 분석 도구 설계 (sub-project B)

작성일: 2026-05-21

## 배경 & 목적

현재 scalping은 누적 손실(-73K)이며, 손실 동인은 같은 종목 재진입 난타와 작은 익절·큰 손절의 비대칭이다. 진입 신호 `호가+구간하단`(orderbook imbalance ≥ 1.3 AND range bottom ≤ 0.4)의 임계값을 어떻게 바꾸면 손익이 개선되는지 **데이터로 검증**하고 싶지만, imbalance_ratio·range_position 값이 그동안 휘발성 로그에만 있어 분석 불가했다(instrumentation gap, 2026-05-21 계측 1차 추가로 signal/entry는 해소).

이 문서는 strategy tuning의 실제 목적 — **"실제 손익 데이터를 분석해 어떤 지표/임계값을 바꾸면 손익 개선이 기대되는지 찾고, 튜닝 조정점을 제안"** — 을 자동화하는 첫 도구(sub-project B)를 설계한다. 궁극 목표는 이 발굴 결과로 기존 scalping을 폐기하고 new-scalping을 만드는 것이며, 그 전체는 다음 3개로 분해된다:

- **A. 라벨 데이터 파이프라인** — 틱 피처 + forward-return 축적 (계측은 본 설계에 일부 포함)
- **B. 발굴/카운터팩추얼 분석 도구** ← **본 설계**
- **C. new-scalping 전략 구현 + 섀도 검증** (B 결과 의존, 별도 spec)

C는 B 없이 룰 확정 불가, B는 데이터 없이 불가하므로 B를 첫 대상으로 정식 설계한다.

## 결정 사항 (브레인스토밍 합의)

- 라벨 = **청산룰 시뮬레이션 P&L** (단순 forward 수익률 아님).
- 카운터팩추얼 = **tighten 우선** + **loosen용 sub-threshold 캡처를 지금 추가**(데이터는 배포 후 축적).
- 분석 차원 = **단변량 + 주요 쌍(imbalance × range_position)**. 다변량 룰 발굴은 C.
- 형태 = **오프라인 분석 스크립트**(기존 `strategy-tuning-analysis` 스킬 툴셋 확장). 자동 스케줄/대시보드는 YAGNI.
- 모집단 = **mock+real 모두**(forward price가 실거래 시세라 mock 신호도 유효한 피처→수익 관계).

## 전체 구조 & 데이터 흐름

```
틱 평가 → (조건 통과) signal/entry 기록  ┐
        → (near-miss)  signal_shadow 기록 ┘ → scan_detail.context = 틱 피처
                                          ↓
            price_backfill 잡 (created_at+12분 후, price_history 기반)
                                          ↓
            scan_detail = 피처 + price_after_1m/2m/3m   ← 라벨 모집단
                                          ↓
   counterfactual_scalping.py: 신호별 청산룰 시뮬 P&L → 임계값 스윕 → 리포트
                                          ↓
                  strategy-tuning.md 갱신 (사람이 판단)
```

핵심 데이터 제약:
- forward price 백필(`jobs/price_backfill.py`)은 `price_at_event` 있는 모든 행을 phase 무관하게 채우되 **`price_history` 커버리지가 부분적**(현재 라벨률 ~20-40%). → 스크립트는 라벨 있는 신호만 분석하고 모집단 N·커버리지를 항상 리포트.
- 시뮬 P&L은 실제 forward price 기반 → mock+real 모두 포함.

## 컴포넌트 1: sub-threshold 캡처 (계측, loosen 모집단)

**문제**: `tick_evaluator.evaluate()`는 imbalance·range 피처를 항상 계산하지만(`details` dict) 임계값 통과 시에만 신호를 발사. near-miss(imbalance 1.0~1.3, 또는 range_position 0.4~0.6)는 미기록 → loosen 분석 불가.

**설계**: 신호 미발사 틱 중 near-miss를 `scan_detail` phase=`signal_shadow`로 기록.
- **기록 조건**: 미발사 + 피처 계산됨(호가 신선) + near-miss 밴드. near-miss = `imbalance_ratio ≥ SHADOW_FLOOR(기본 1.0)` OR `range_position ≤ SHADOW_RANGE_CEIL(기본 0.6)`.
- **쓰로틀**: 기존 `_tick_reject_cache` 패턴 — 종목별 30초 1건. (모니터링 ~40종목 기준 일 최대 ~3만 행, 현 candidate와 동급, floor로 더 감소.)
- **저장**: `context=details`(imbalance_ratio·range_position·range_width_pct·exec_strength·change_pct·recent_60s_pct·tick_rate·volume_1s), `price_at_event=current_price`(백필이 라벨링).
- **phase 분리**: `signal_shadow` → 기존 signal/entry 카운트 오염 없음.
- **상수**: `SHADOW_FLOOR`, `SHADOW_RANGE_CEIL`은 코드 상수(추후 조정 가능).
- **구현 위치**: `tick_evaluator.evaluate()`가 near-miss 시 `details`를 담은 경량 결과 반환 + 엔진의 기존 reject 기록 분기에서 `signal_shadow` 기록 추가.

어느 조건이 막았는지 별도 플래그 불필요 — context의 imbalance_ratio·range_position 값으로 분석 시 도출.

## 컴포넌트 2: 분석 스크립트 `counterfactual_scalping.py`

`.claude/skills/strategy-tuning-analysis/scripts/`에 번들. 운영 컨테이너에서 실행.

### 단계
1. **라벨 모집단 구성**: scan_detail에서 `strategy_type='scalping'`, phase ∈ {`signal`,`entry`,`signal_shadow`,주문실패 `entry_rejected`}, `context` 있음, `price_at_event` 있음, `price_after_1m/2m/3m` 중 ≥1 있음.
2. **라벨 = 청산룰 시뮬 P&L**: forward path `[price_at_event,+1m,+2m,+3m]`에 실제 스캘핑 청산룰(stop_loss %, be_plus, take_profit, timeout) 재생 → 신호별 추정 실현손익(수수료 차감) + 승/패. 비진입(shadow)도 동일 라벨. 청산 파라미터는 scalping config/상수에서 읽어 라이브와 일치.
3. **단변량 스윕**: 각 피처(imbalance_ratio, range_position, range_width_pct, exec_strength, change_pct, recent_60s_pct, tick_rate, volume_1s)에 대해
   - tighten: 발사 신호 모집단에서 임계값 상향 → 남는 신호 수/승률/시뮬 P&L vs 제거분.
   - loosen: shadow 포함 모집단에서 imbalance 하향 또는 range_position 상한 상향 → 새 진입 신호 + 시뮬 P&L.
   - 출력: 후보 임계값별 표 + 시뮬 P&L 합 최대(최소 표본 조건) 지점 하이라이트.
4. **pairwise**: imbalance × range_position 2D 버킷 그리드 → 셀별 승률·시뮬 P&L·건수 → 고수익 영역.
5. **출력**: 모집단 N + 라벨 커버리지, 현 임계값 베이스라인(imbalance≥1.3 & range≤0.4 시뮬 P&L), 피처별 스윕표, pairwise 그리드, "권장 임계값 + 기대 시뮬 P&L 델타" 한 줄. mock+real 분리 표기. 사람이 strategy-tuning.md에 기록.

## 테스트 (순수 로직, tests/ 미러)
- **청산룰 시뮬 P&L 함수**: 합성 forward path — stop_loss 히트 / take_profit 히트 / 평탄 timeout / be_plus 케이스별 P&L 부호·청산사유 검증.
- **임계값 스윕 집계**: 알려진 피처+라벨 소형 합성셋 → 임계값별 건수·시뮬 P&L 검증.
- **shadow 캡처 게이팅**: near-miss 틱 → signal_shadow 기록, floor 미만 평탄 틱 → 미기록, 종목별 30초 쓰로틀 검증.

## 한계 (명시)
1. 라벨 커버리지 부분적(~20-40%, price_history 의존) → 커버리지 리포트, 선택 편향 가능성 명시, 저커버리지 결과 참고용.
2. intrabar 근사 — 3포인트뿐 → 절대 P&L 근사, 임계값 간 상대 비교 유효.
3. loosen은 축적 필요 — signal_shadow는 배포 후부터, 의미 있는 분석은 수 주 뒤. tighten은 기존 발사 신호로 더 빨리 가능.
4. 체결·시장충격 무시 — price_at_event 진입 가정(스캘핑 소액이라 합리적).
5. 재진입 상호작용 미모델링 — 신호 독립 평가. 재진입 캡 분석은 별건([R], analyze_strategy_pnl.py).

## 산출물 (B 범위)
1. 코드: sub-threshold 캡처(tick_evaluator + engine) + `counterfactual_scalping.py`.
2. `strategy-tuning-analysis` SKILL.md: 카운터팩추얼 워크플로 추가.
3. 테스트 3종.

## B 범위 밖 (후속 sub-project)
- C: new-scalping 전략 구현 + 섀도 검증.
- 자동 스케줄 리포트/대시보드(접근법 2).
- 다변량 룰 발굴(결정트리 등).
