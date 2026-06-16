# ADR 0002 — Dante 오버나이트 전략군 진입엣지 조사 + breakout 실현변동성 진입게이트

- 상태: **Accepted (코드 구현 완료, 라이브 활성화 대기)** — 활성화는 2026-06-16 16:00(장 마감) 이후 예정
- 날짜: 2026-06-16
- 관련: [strategy-tuning.md](../strategy-tuning.md) 조치 큐 / 메모리 `project_overnight_gap_defeats_stops`
- 코드: `feat(breakout) d6876fb` (cf 도구 `74cf447`·`72d5d49`)

> **이 ADR의 1차 목적은 롤백 가능성이다.** 전략 파라미터를 바꾸기 전, "변경 전 상태"와 "되돌리는 방법"을
> 박제해 둔다. 활성화 후 forward 성과가 변경 전보다 나쁘면 [§롤백 절차](#롤백-절차)로 즉시 원복한다.

## Context

Dante(종가돌파추격=`breakout`/`closing_price` 엔진, 눌림목반등=`pullback`) 3개 일봉 전략의 최근 손실이 컸다
(real 합산 약 -342,715원/1개월). 2026-06-16 deep-research 조사 결과:

- **구조 진단**: 세 전략 모두 "15:20 종가 매수 → 익일 시초가/오전 청산" = **오버나이트 갭 방향 베팅**.
  손절의 거의 전부가 익일 09:00~09:01 시초가 체결 = 갭다운이 시가에서 SL을 관통. 손실의 46%가 단일
  거래(대덕전자 -156,507) — 소수 종목의 갭다운이 본질.
- **SL/TP 값 튜닝은 무효**: 실거래·cf 모두 확인. breakout cf는 SL 확대 시 흑자처럼 보이나 **아티팩트**
  (익일-전저점 모델이 10:00 강제청산 컷오프 미반영; 라이브 손절은 전부 갭다운이라 SL 무관).
- **사이징**: cf `--sizing`(신규 도구)으로 closing/breakout은 inverse_vol이 손실 16%↓·variance↓를 보였으나
  알파가 아닌 risk 재분배(여전히 음수), 코드 변경 필요 → 제안 단계 보류.
- **진입엣지(채택 레버)**: 진입 직전 실현변동성이 **breakout에서만** cf+라이브 양쪽에서 손익을 가른다.
  - cf vol 게이트 스윕: `vol≤0.05` → net **-0.417% → -0.171%**, 승률 34→38%, 거래 161/209(77%) 유지
    (gross +0.16% ≈ 손익분기 도달).
  - 라이브 교차검증(실거래 진입 종목의 진입직전 vol ↔ 익일 갭): breakout `corr = -0.313`
    (저변동 갭 +4.81% vs 고변동 -1.49%, 단조). **cf와 라이브가 같은 방향**.

## Decision

**`breakout` 스캐너에 "진입 직전 실현변동성 상한" 진입게이트를 추가한다.** 고변동 종목의 돌파는 익일
갭다운 경향이 강하므로 진입에서 배제한다.

- `breakout_scanner.py`: `compute_realized_vol()`(직전 20일 close-to-close 수익률 모표준편차 —
  cf `counterfactual_daily.realized_vol`과 동일 정의) + `_evaluate()`에 게이트(close 검증 다음·점수 전,
  초과 시 `reason="realized_vol_too_high"` 기각).
- 설정 키: `config.scanner.max_realized_vol`. **기본 `None`=비활성**(라이브 config에 키가 없으면 현행 동작
  그대로). `seeds.py`에는 교차검증값 `0.05` 기재.
- 추가 KIS API 호출 0 — 스캐너가 이미 가진 `daily_prices`로 계산.

**핵심 설계: config-gated(기본 off)** — 코드 배포만으론 라이브 거래가 바뀌지 않는다. 활성화/롤백이 모두
config 한 줄로 끝나며 코드 revert가 불필요하다(A/B·원복 비용 최소).

### 함께 내린 "변경하지 않음" 결정 (rejected alternatives)

| 후보 | 판정 | 근거 |
|---|---|---|
| breakout SL 확대(-0.03→-0.06+) | **기각** | cf 흑자전환은 아티팩트. 라이브 손절 전부 갭다운(SL보다 깊음), "-3.0% 정확히" 청산 0건 |
| 변동성 역가중 사이징(closing/breakout) | **보류** | cf inverse_vol 손실 16%↓이나 알파 아님(여전히 음수)·코드 변경 필요. 진입게이트가 더 직접적 |
| closing_price 변동성 진입게이트 | **기각** | cf는 개선처럼 보이나 라이브 `corr +0.140`(정반대) — cf/라이브 충돌(volume_ratio_min 기각과 동형) |
| pullback 변동성 게이트/사이징 | **무효** | 고변동이 오히려 나음(라이브 `corr +0.209`). 현행 유지(이미 라이브 68% 승) |
| closing_price 일봉 진입 튜닝 전반 | **레버 아님** | 모든 진입 스윕이 개선 없음/라이브 충돌 → 일봉 진입엣지가 안 잡힘. 레버는 사이징/비중 축소 |

## 변경 전 상태 (롤백 타겟 스냅샷)

활성화 시 **유일한 delta는 `scanner.max_realized_vol` 키 추가(없음/None → 0.05)** 이다. 나머지 breakout
파라미터는 불변. 되돌릴 기준 상태:

```
breakout_strategy.config (2026-06-16 변경 전):
  scanner:
    min_change_rate: 0.03
    max_change_rate: 0.20         # 2026-06-04 0.25→0.20 (별도 변경, 이 ADR 범위 밖)
    volume_ratio_min: 1.5
    close_vs_high_min: 0.95
    close_vs_high_exclude: 0.90
    high_lookback: 20
    high_lookback_strong: 60
    high_lookback_strongest: 120
    min_trading_value: 50000000000
    max_candidates: 10
    scan_universe_limit: 60
    # max_realized_vol: (없음 = 게이트 비활성)   ← 이 ADR이 추가하는 항목
  exit_rules: stop_loss -0.03 / take_profit 0.10 / force_exit 10:00 / partial_tp [5%·50%, 10%·100%]
  position_sizing: min 0.20 / base 0.30 / max 0.45 / tier_base 50 / tier_max 80
```

변경 전 성과 기준선(real, LIFO): breakout 종결 13~14건, 승률 54~57%, 순손익 약 -271,780(대덕전자 -156,507
단일 거래가 57% 차지). **이 기준선보다 forward 성과가 나빠지면 롤백 판단.**

## 활성화 절차 (계획 — 2026-06-16 16:00 이후)

게이트는 현재 라이브에서 **비활성**(config에 키 없음). forward 테스트 시작 = 라이브 거래 동작 변경이므로
장 마감 후 수행:

1. `main` push → CI/CD가 코드 배포(게이트 capability 컨테이너 반영, 아직 off).
2. Oracle DB: `breakout_strategy` config의 `scanner.max_realized_vol = 0.05` 설정(UPDATE).
   - seeds는 insert-only라 기존 라이브 행은 자동 갱신 안 됨 → DB UPDATE 별도 필요.
3. `auto-stock-trading` 재시작(또는 핫리로드)으로 발효.
4. 활성화 후 scan 진단에 `realized_vol_too_high` 기각이 집계 → forward 추적.

## 롤백 절차

**코드 revert 불필요 — config-gated이므로 설정만 되돌리면 변경 전 동작과 완전히 동일하다.**

- **즉시 비활성(권장 롤백)**: Oracle DB에서 `breakout_strategy` config의 `scanner.max_realized_vol`을
  `null`로 설정(또는 키 제거) → trading 재시작. 게이트 off = [변경 전 상태](#변경-전-상태-롤백-타겟-스냅샷)와 동일.
- **코드까지 제거(완전 원복)**: `git revert d6876fb` (+ seeds의 `max_realized_vol: 0.05` 라인 제거).
  단 config-gated라 보통 불필요.
- **임계값만 조정**: forward에서 0.05가 과/소차단이면 DB의 값만 변경(예 0.06으로 완화). cf 스윕 참고:
  0.04(N=115)·0.05(N=161)·0.06(N=184) — 낮출수록 엄격·표본 감소.

## Consequences

- (+) breakout 진입에서 고변동(갭다운 위험) 종목 배제 → cf 기준 net -59%·손익분기 근접. 추가 API 0.
- (+) config-gated off-by-default → 배포 무해, A/B·롤백이 config 한 줄. 코드 회귀 위험 최소(TDD 4테스트).
- (−) 라이브 교차검증 표본이 N=12로 얇다 → **forward 검증 전제**. 변경 전 기준선 대비 추적 필수.
- (−) 흑자 전환은 아님(손익분기 근접). 진입엣지 음수의 근본은 별도 과제(closing_price는 비중 축소 검토 대상).
- 적용 범위는 `breakout`만. `closing_price`·`pullback`은 이 게이트를 쓰지 않는다(위 표 근거).
