# ADR 0003 — swing(MA20 눌림목) 전략 비활성화

- 상태: **Superseded (2026-06-17)** — 코드 완전 제거됨. 최초 Accepted(2026-06-16): 라이브 `is_active=false` 적용·배포 검증 완료
- 날짜: 2026-06-16 (Accepted) → 2026-06-17 (코드 제거)
- 결정: 최초 코드 제거가 아닌 **비활성화**(가역). **2026-06-17 후속 결정으로 엔진/스캐너/시드/프론트/DB 행까지 전량 제거**(drop 마이그레이션 `z8r9s0t1u2v3`). 재도입은 신규 구현 필요. 관련 [strategy-tuning.md](../strategy-tuning.md) §swing(MA20)

> 롤백(재활성화)이 1줄이라 ADR로 결정·근거·복귀 방법을 박제한다. 체제가 바뀌어 다시 유효해지면 복귀한다.

## Context

`swing_ma20_pullback`(MA20 눌림목, 예약형 스윙)의 실거래(real, N=11 종결)가 구조적으로 적자다.

- **손익비 역전(설계상)**: 분할익절 `[1%·25%, 2%·25%, 3%·25%]`이 승자 상단을 클리핑(평균 승 **+2.35%**),
  손절은 `-5%`이나 **멀티데이 보유분이 익일 갭다운으로 손절선을 관통**(평균 패 **-6.0%**, 실현 -5.1~-7.8%).
- **손익분기 승률 ≈ 72%** (= 6.0/(6.0+2.35)) 가 필요한데 **라이브 승률 36%** → 기대값 **-3.0%/건**
  (전 전략 중 최악, LIFO 실측 -3.25%). 36% 승률에서 본전이 되려면 평균 익절이 +10.7%여야 하나
  분할익절 캡 구조상 불가능.
- **도입 명제 무효화**: 도입 근거였던 shadow 백테스트(MA20 눌림목 +4.44M/6개월)가 라이브에서 재현 안 됨
  (라이브 청산룰·갭·우선주/저유동 유니버스 미반영 추정).
- 부가 악재: 우선주·지주·저유동(천일고속 24.5만원/주) 유입, 손절 종목 익일 재진입→재손절(천일고속 -18K).

근본 원인은 진입 게이트가 아니라 **(a) 손익비 구조 + (b) 멀티데이 갭 노출**이며 둘 다 튜닝으로 못 고친다
(갭은 Dante family와 동일 — "SL 튜닝 무의미"). → 전략 자체를 멈춘다.

## Decision

**`swing_ma20_pullback`을 비활성화한다(`is_active=false`).** 코드 제거가 아닌 비활성화를 택한 이유:

- 매매 중단 목적은 비활성화로 100% 달성(동일 효과).
- 코드 제거는 19파일/25참조(FE 6 + BE 13, 공유 `swing/` 엔진 포함)에 걸친 고위험 변경 — swing_rsi·
  swing(공시)와 공유 엔진을 건드려 회귀 위험이 크고, 이득은 "죽은 코드 청소"뿐.
- 비활성화는 1줄·가역 — 체제 변화 시 복귀 용이(ADR 0002 롤백 철학과 정합).

적용:
- 라이브: `strategy_config` `name='swing_ma20_pullback_strategy'` → `is_active=false` (DB UPDATE).
- 코드: `seeds.py`의 해당 시드 `is_active=False` (fresh install·`reset_to_defaults` 모두 비활성 유지 —
  배포 시 자동 실행되는 `seed_strategy_configs`는 insert-only라 기존 행 불변이지만, 수동 "기본값 초기화"가
  재활성화하지 않도록 시드도 맞춤).
- 보유분: 미청산 5종목(≈404K: 유유제약2우B·하이트진로홀딩스·CR홀딩스·현대건설우·JW중외제약).
  **시스템이 비활성 전략 보유분을 엔진 init(기동/핫리로드) 시점에 자동 시장가 청산한다**
  (`multi_engine.py:149 _liquidate_inactive_holdings` → `holding_sync.liquidate_inactive`, price=0).
  단 매 사이클 루프가 아니라 init 1회. 배포 검증(2026-06-16 15:42 재시작) 시 5종목 청산을 시도했으나
  **장 마감 후라 전부 실패**(`장운영시간 아님(129)`). → 다음 **장중 init(재시작/리로드)**에 자동 청산되거나,
  그 전에 사용자가 수동 시장가 청산. init은 현재 보유 기준이라 수동 선청산해도 이중매도 없음.
  (선택: 06-17 장초 수동 청산.) 보유/KIS 불일치 관찰: 유유제약2우B DB 23 vs KIS 17(분할익절 차감 지연).

## Alternatives considered

1. **코드 완전 제거** — 가장 깨끗하나 19파일/공유 엔진 고위험. 급하지 않음. 필요 시 swing 계열 전체
   (swing_rsi·공시도 거의 미작동) 정리 차원의 별도 PR로 분리.
2. **신규 진입만 중단·관찰 지속** — 구조적 적자라 반등 기대 근거 약함. 보유분도 같은 갭 리스크.
3. **청산룰/사이징 튜닝으로 존속** — 손익비 역전·갭은 튜닝 불가(72% 승률 요구). 기각.
4. **(채택) 비활성화 + 수동 청산** — 저위험·가역·즉효.

## 변경 전 상태 (재활성화 타겟 스냅샷)

```
swing_ma20_pullback_strategy (2026-06-16 비활성화 전):
  is_active: true
  exit_rules: stop_loss -0.05(on) / partial_take_profit [1%·25%, 2%·25%, 3%·25%](on) / force_exit(off)
  position_sizing: base_ratio 0.35
  scanner: MA20 눌림목 (진입 09:45, 예약형)
성과 기준선(real, LIFO): 11 종결 / 승률 36% / 평균 -3.25% / 순손익 약 -92,379 (전 전략 최악)
```

## 롤백 (재활성화)

- 라이브: `strategy_config` `is_active=true`로 UPDATE + trading 재시작/리로드.
- 코드: `seeds.py` 해당 시드 `is_active=True` 복귀.
- 단, 위 손익비 구조가 그대로면 재활성화 전 **청산룰(분할익절 캡)·유니버스(우선주/저유동 배제)·갭 노출**을
  먼저 손봐야 함. 그대로 켜면 동일 적자 재현.

## Consequences

- (+) 구조적 적자(전 전략 최악 -3.25%/건) 출혈 중단. 자본을 다른 전략에 재배분 가능.
- (+) 비활성화라 가역 — 코드·이력 보존, 1줄로 복귀.
- (−) 죽은 코드(swing_ma20 관련 19파일 참조) 잔존 — 후속 청소 과제로 남김(swing 계열 일괄 정리 시).
- 보유 5종목은 **시스템이 다음 장중 엔진 init 시 자동 시장가 청산**(또는 그 전 수동 청산). 청산 전까지 노출 유지.
- swing_rsi·swing(공시)는 영향 없음(별개 strategy_type, 공유 엔진은 비활성 분기만 안 탐).

---

# 부록 — scalping_vwap·daytrading 진입 선별 강화 (2026-06-16)

> ADR 파일을 늘리지 않기로 해, 같은 날 내린 인트라데이 2전략 진입 선별 튜닝 결정을 이 문서에 함께 박제한다.
> 본 ADR(swing_ma20 비활성화)과는 별개 결정이며, 상세 근거·수치는 [strategy-tuning.md](../strategy-tuning.md) §scalping_vwap·§daytrading.

- 상태: **Accepted** — 라이브 DB UPDATE+재시작 발효, seeds·코드 push 배포 완료(main 305b876·9ebb3a4·72f32c1).
- 공통 명제: 두 전략 모두 청산룰은 이미 작동(트레일링·TPL)하나 **손절 출혈이 견인분을 상쇄**한다. 청산이 아니라 **진입 품질**이 유일 레버 → "손실 확률 높은 종목을 덜 사도록" 진입 조건을 좁힌다.

## scalping_vwap — VWAP 깊은 할인 진입으로 선별

- **Context**: real 66종결 42%·-123,459. 손절(tick_stop_loss) 18건 -217K가 견인(트레일링 12건 +82K)을 전부 상쇄. cf(`counterfactual_scalping_vwap.py`) 운영점(range≤0.25)에서 **VWAP 대비 진입 할인폭이 깊을수록 승률 단조 상승** — 실트리거 51%→63%, shadow 53%→58%.
- **Decision**: 두 config 키 동시 조정(세트).
  - `tick_screening.vwap_max_gap_pct` **-0.005 → -0.008** (VWAP -0.8% 아래에서만 진입 = SL 출혈 차단).
  - `tick_screening.range_bottom_threshold` **0.25 → 0.4** (vwap 조이기로 잃는 진입량 보전, cf 중립~양).
- **한계**: cf는 gross%라 단독 흑자 전환 보장 못 함(실행비용이 얇은 엣지 잠식). 진입량 -42~63% → forward에서 "굶주림" 점검 필요.

## daytrading — 오후 VWAP눌림 진입 차단 + 진입 피처 계측

- **Context**: real 47종결 36%·-47,204. 진입유형×시각 직접매칭 — ORB 오전 09시 56%승 +0.717(수익 코어) vs VWAP눌림 13시 17%승 -0.628(최악)·12시만 +0.513. **단, scalping_vwap식 cf 검증 불가**: `counterfactual_daytrading.py`는 청산 전용(진입창 변경 못 재생) + 진입 판단 피처가 scan_detail 미저장(계측 공백).
- **Decision**:
  1. `trading_windows.pullback_end` **14:30 → 13:00** (오후 VWAP눌림 진입 차단). cf 미검증·소표본이라 **forward 전제 판단 적용**(데이터 직접근거 + "오전고점→오후반납" 기존 구조와 정합).
  2. **진입 피처 계측 신설**(`daytrading/entry_features.py`): signal context에 `pre5m_change_pct·vwap_gap_pct·intraday_pullback_pct·or_width_pct` 로깅. rsi는 daytrading 게이트 미사용이라 제외. → 다음 분석이 이 피처로 scalping_vwap식 진입조건 스윕 가능(정공법).
  3. **스캔 구동시간 정렬 버그 수정**: 후보 스캔 상한이 리터럴 14:30 하드코딩이라 pullback_end와 드리프트 → `_in_scan_window` 헬퍼로 `pullback_end`에 묶음. 13:00 이후 불필요 KIS 폴링·구독 차단. 보유 청산은 스캔 무관(틱 청산+30초 REST)이라 안전.

## 롤백

- scalping_vwap: `vwap_max_gap_pct` -0.005 / `range_bottom_threshold` 0.25로 DB UPDATE + seeds 복귀 + 재시작.
- daytrading: `pullback_end` 14:30으로 DB UPDATE + seeds 복귀. 진입 피처 로깅·스캔 정렬은 부작용 없는 계측/정합 수정이라 롤백 불요(원하면 커밋 revert).
- 공통: 모두 config 키(즉시 가역) 또는 부작용 없는 코드. forward ~50건 후 다음 `/strategy-tuning-analysis`가 효과 재평가.
