# Dante 3전략 스코어링 재설계 (closing_price / breakout / pullback)

**날짜:** 2026-04-27
**상태:** **P0 구현 완료 (2026-04-27, merge `3e87671`) — 운영 검증 SQL 대기 중**. P1~P4는 미진행.
**대상 전략:** `closing_price` (Dante Core), `breakout` (Dante 종가돌파추격), `pullback` (Dante 눌림목반등)

## 진행 상태 (Quick Reference)

| Phase | 상태 | 다음 트리거 |
|---|---|---|
| **P0** 진입 시점 로깅 | ✅ **완료** (구현 + merge `3e87671`) | 운영 배포 후 1~2 거래일 데이터로 `docs/runbooks/dante-scoring-p0-verification.md` SQL 실행 |
| **P1** 후행 분석 | ⏳ 대기 | P0 운영 검증 SQL 합격 후 implementation plan 작성 |
| **P2** 의사결정 (score 항목 / 게이트 임계값) | ⏳ 대기 | P1 리포트를 보고 사용자와 합의 |
| **P3** Shadow 구현 | ⏳ 대기 | P2 합의 후 plan 작성 |
| **P4** Shadow 검증 → 정식 전환 | ⏳ 대기 | Shadow 누적 50건+ 또는 1~2주 |

---

## 1. 배경 및 문제

### 1.1 관찰된 문제 (2026-04-20 ~ 2026-04-24)

이번 주 3전략의 후행 분석 결과 (실현된 진입만 집계):

| 전략 | 실현 건 | 미청산 | 평균 수익률 | Pearson(score, ret) | Spearman |
|---|---:|---:|---:|---:|---:|
| Dante(Core) | 5 | 2 | -4.62% | **-0.733** | **-0.700** |
| Dante(종가돌파추격) | 5 | 7 | -2.06% | **-0.735** | **-0.700** |
| Dante(눌림목반등) | 8 | 6 | -1.11% | -0.231 | +0.024 |

- 3전략 모두 평균 수익률이 음수.
- closing_price · breakout는 **score-수익률이 강한 역상관** (높은 점수가 더 손실).
- pullback은 무상관에 가까움.
- score 공식이 실제 수익 기여도를 반영하지 못하고 있음을 시사.

### 1.2 데이터 제약

분석/재설계 진행을 막는 두 가지 제약을 먼저 정리한다.

**제약 1 — 표본 부족.** 지난 주(4/13~17)는 entry 0건, 이번 주만 18건 실현. 전략당 5~8건은 임계값 결정에 빈약하다.

**제약 2 — 진입 시점 지표가 DB에 없음.** `scan_detail.signals` / `scan_detail.context` 컬럼은 모든 phase에서 JSON `null`이다. `record_scan_detail()` 함수는 이미 `context: dict | None` 파라미터를 받지만, 3개 전략 engine/scanner가 호출 시 채우지 않고 있다.

이 두 제약 때문에, "상관관계 있는 조건을 즉시 찾아 score를 다시 짠다"는 단일 단계 구현은 불가능하다. **로깅 정상화 + 후행 분석 + Shadow 검증의 다단계 접근**이 필요하다.

---

## 2. 설계 결정 요약

| 항목 | 결정 | 근거 |
|---|---|---|
| feature 풀 | 현 score 구성요소 + 시장/세션 컨텍스트 (KOSPI·KOSDAQ 마감 등락률, 시초가 갭, AI advisor 등급/판정, 진입 시각) | 전체-깎이는 패턴은 장세 편향 가능성이 가장 큼. 종목별 추가 기술지표(RSI/ATR 등)는 18건에선 과적합 위험. |
| 재구현 형태 | **항목 가감 + 게이트 분리** | score는 종목 강도, 게이트는 시장/세션 컨텍스트로 책임 분리. 단일 점수에 매크로/노이즈를 섞지 않음. |
| 게이트 모드 | **분석 결과 보고 결정** | 18건으로 임계값 자신 있게 못 정함. 인터페이스는 block / size_multiplier 둘 다 받을 수 있게 두고, 모드/임계값은 P2에서 합의. |
| 분석 산출물 | 일회성 Python 스크립트 + 마크다운 리포트 | 향후엔 SQL 한두 줄로 충분. backend 영구 모듈로 키울 명분 약함. |
| 운영 적용 | **Shadow 1~2주 → 정식 전환** | 18건 임계값 일반화를 운영 데이터로 검증. 스캘핑 재설계와 동일한 Phase 1 shadow 패턴. |
| score 가감 단위 | 전략별 별도 | 3전략 score 공식이 모두 다름 (volume/high/bb · change/vol/close · high/pullback/value). |
| 게이트 단위 | 3전략 공통 | 매수 시점이 모두 종가(15:20) 부근으로 동일하므로 시장/세션 컨텍스트가 공통. |

---

## 3. 전체 Phase 흐름

```
P0. 진입 시점 로깅            P1. 후행 분석              P2. 의사결정
   (운영 영향 0)         →      (운영 영향 0)        →     (사용자 합의)
        ↓                            ↓                          ↓
  scan_detail.context          docs/analyses/             spec에 임계값
   (현 지표 + 컨텍스트)         리포트 + 표                추가 commit
                                                                ↓
                                                     P3. Shadow 구현
                                                     (운영 영향 0,
                                                      신·구 동시 계산)
                                                                ↓
                                                     P4. Shadow 검증
                                                     ─ 합격 → 정식 전환
                                                     ─ 불합격 → 수정 또는
                                                                재분석으로 회귀
```

각 Phase는 독립 commit/PR로 종료한다. Phase 사이에 사용자 게이트가 있다.

---

## 4. Phase 0 — 진입 시점 로깅

> **상태: ✅ 구현 완료 (2026-04-27, merge `3e87671`)** — 17개 commit, 28 단위 테스트 통과. plan은 `docs/plans/2026-04-27-dante-scoring-p0-logging.md`. 운영 검증은 `docs/runbooks/dante-scoring-p0-verification.md`의 SQL 1·2·3 실행 결과를 기다린다. 합격 시 P1 시작.

### 4.1 저장 위치

기존 컬럼 `scan_detail.context` (JSONB. 모델은 `JSONB`로 정의되었으나 DB는 `json` 타입으로 적용되어 있음 — 마이그레이션은 별도 안 함, 기능에 영향 없음). `record_scan_detail()` 호출 시 `context=` 파라미터를 채우는 방식.

새 컬럼 추가 없음. 새 테이블 없음.

### 4.2 컨텍스트 스키마 (JSON 키)

3전략 공통:

```jsonc
{
  // 종목/세션 (모든 전략 동일)
  "captured_at": "2026-04-27T06:20:00Z",   // 컨텍스트 캡처 시각 (UTC)
  "captured_phase": "candidate",           // candidate | ai_pass | entry_approved | entry_rejected
  "session": {
    "kospi_change_pct": -0.42,             // 당일 마감 등락률 (%). KIS API 실패 시 null
    "kosdaq_change_pct": -0.85,            // 당일 마감 등락률 (%). KIS API 실패 시 null
    "trading_minute_kst": "15:20"          // 진입 시각 (오전/오후 구분 + 미세 분석)
  },

  // 전략 score 구성요소 (전략별 키 다름)
  "score_components": {
    // closing_price: volume_ratio / high_change_pct / bb_proximity (P3까지 null) / trading_value / total_score
    // breakout:      change_rate / volume_ratio / close_vs_high / trading_value / total_score
    // pullback:      high_change_pct / pullback_pct / trading_value / total_score
    // RestoredCandidate fallback: { "total_score": ..., "_restored": true } only
  },

  // AI advisor 판단
  "ai": {
    "verdict": "buy_ok",                   // buy_ok | skip
    "confidence": 0.78,                    // 0.0~1.0
    "reason": "강한 마감 + 거래량 정상화",
    "extra": { "gap_up_probability": "high" }  // closing_price/breakout
    // pullback uses {"bounce_score": 82}
  },

  // (Phase 3에서 추가) Shadow 비교 키
  "shadow": null
}
```

> **참고 (구현 현황):** `kospi_change_pct` / `kosdaq_change_pct`는 KIS 지수 API가 일시적으로 실패하면 `null`로 기록된다. 매매 자체는 계속 진행되며, engine 로그에 `context 컨텍스트 준비 실패 — context는 부분/null로 기록됨` 경고가 함께 남는다 (P0 fail-safe 계약).

> **개별 항목 점수(`volume_score`, `high_score` 등)는 P3에서 신 score 비교 시 추가.** 현재는 raw 입력과 `total_score`만 기록한다.

### 4.3 호출 지점

| 전략 engine 파일 | candidate 기록 | ai_pass / entry_approved 기록 | entry/체결 기록 |
|---|---|---|---|
| `closing_price/engine.py` | line 339 부근 `record_scan_detail(... phase="candidate", ...)` | line 368 부근 동일 함수, phase 파라미터화 | `record_entry_detail()` 호출부 |
| `closing_price/engine.py` (breakout 분기) | 동일 위치, scanner만 다름 | 동일 | 동일 |
| `pullback/engine.py` | `record_scan_detail(... phase="candidate", ...)` 호출부 | 같은 함수, phase 파라미터화 | `record_entry_detail()` 호출부 |

각 호출부에 `context=build_entry_context(...)` 인자 추가. `build_entry_context()`는 새 헬퍼.

**위치 결정 룰 (P0 구현 시점):**
1. `app/worker/trading/strategy/` 아래에 `_shared/`나 `common/` 디렉토리가 이미 있으면 그곳 — 워커 전용 유틸이 모인 곳에 둠.
2. 없으면 `app/common/market/entry_context.py` — 시장/세션 정보를 합치는 책임이라 `common/market`이 합리적.
3. 어느 쪽이든 단일 모듈, 의존 방향은 `worker → common`만 허용 (백엔드 컨벤션).

`build_entry_context()`의 책임:
- session 정보 조회: `app/common/market/` 또는 `app/external/kis/` 아래 KOSPI/KOSDAQ 일봉/시세 유틸이 있는지 우선 검색하여 재사용. 없으면 KIS REST 시세 클라이언트(`app/external/kis/`)를 사용해 신규 헬퍼 작성.
- score 구성요소를 dict로 정규화 — 전략별 dispatcher. scanner의 candidate dataclass에서 추출하거나, scanner가 노출하는 to_score_components() 메서드를 추가하여 사용.
- AI 판단은 advisor 결과 객체에서 추출. AI advisor의 등급 필드명/값 도메인은 `app/worker/trading/ai_advisor/` 코드에서 확인 후 그대로 사용 (별도 매핑 정의하지 않음 — 이미 도입된 도메인 용어 재사용).

> **주의**: candidate phase에선 AI advisor 결과가 아직 없다. `ai`는 `null`로 채우고, ai_pass / entry_approved / entry phase에서 갱신한다 (별도 record가 아닌, 동일 `pipeline_id`로 묶이는 후속 phase record들이 갱신본을 가짐).

### 4.4 운영 검증

- 코드 머지 후 1~2 거래일치 데이터로 다음을 확인:
  - `scan_detail.context::text <> 'null'` count = 전체 entry/candidate count
  - 키 누락 없음 (각 전략별 score_components 키 셋 검증 SQL)
- 검증 통과 후 P1 진입.

---

## 5. Phase 1 — 후행 분석

### 5.1 입력

- `scan_detail`에서 phase ∈ {entry, entry_approved}, 전략 ∈ {closing_price, breakout, pullback}, 4/20~ 가장 최근까지.
- `trade`에서 동일 종목·전략·trading_mode의 buy/sell 매칭.
- 진입 시점 컨텍스트가 DB에 없는 4/20~24분 18건은 **KIS 일봉 API로 역산** (KOSPI/KOSDAQ 마감 등락, 진입일 종가/고가/거래량 등). 4/27 이후 진입분은 P0 로깅이 채운 `scan_detail.context`를 직접 사용 (검증을 겸함).

### 5.2 산출물

`backend/scripts/analysis/score_vs_return_2026w17.py`:
- 입력: 분석 시작/종료 일자 (CLI 인자)
- 출력: `docs/analyses/2026-04-XX-score-vs-return.md` (마크다운)

리포트 내용 (필수 항목):
1. 표본 요약 — 전략별 진입/실현/미청산 건수, 평균/중앙값 수익률
2. score vs 수익률 — 전략별 산점도(텍스트 표) + Pearson/Spearman + score 구간(상위/중위/하위)별 평균
3. 시장/세션 컨텍스트 vs 수익률 — KOSPI/KOSDAQ 등락 구간(예: <-1%, -1~0%, 0~+1%, >+1%)별 평균/승률, AI 등급별 평균/승률, 시각(오전/오후)별 평균/승률
4. 시초가 갭 vs 수익률 (사후 분석용) — 다음 거래일 시가 갭 분포와 수익률 관계. 게이트 후보가 아니라 score 항목 후보 평가용
5. **권고안 초안** — feature별로 "score 항목 후보 / 게이트 변수 후보 / 둘 다 / 둘 다 아님"을 사람이 읽기 쉽게 정리. 임계값은 제안하지 않음 (P2에서 사람이 결정).

### 5.3 표본 정책

미청산 건은 분석 대상에서 제외하지 않고, 두 묶음으로 나눠 같이 보고한다:
- **realized**: buy + sell 모두 체결 → 수익률 = (avg_sell - avg_buy) / avg_buy
- **open**: sell 미체결 → "open" 표기, 분석에는 미사용 (단, "어떤 score/context가 청산까지 못 가나"의 사후 점검에는 사용 가능)

---

## 6. Phase 2 — 의사결정

P1 리포트를 받고 사용자와 다음 항목을 합의한다. 결과는 본 spec 문서의 별도 섹션으로 추가 commit한다.

| 결정 항목 | 형식 |
|---|---|
| 전략별 신 score 공식 | `score = w1*comp1 + w2*comp2 + ...` (가중치 + 항목 리스트) |
| 게이트 변수 | 사용할 컨텍스트 변수 목록 (예: kospi_change_pct, ai.tier) |
| 게이트 모드 | block / size_multiplier / hybrid |
| 게이트 임계값 | 변수별 경계값 + 모드별 동작 (예: kospi_change_pct ≤ -1.5% → block, 이외 통과 시 size 100%) |

### 의사결정 기준 (가이드)

- **score 항목 가감**: P1 리포트에서 score 구성요소 중 수익률과 |Spearman| < 0.15 인 항목은 제거 후보, > 0.30 인 새 feature는 추가 후보.
- **게이트 모드**: 변수의 분포가 명확히 이항(bimodal)이고 음수군 100%가 한쪽에 몰려 있으면 hard block, 그렇지 않고 단조 감소면 size_multiplier, 강한 음의 영역만 차단되는 형태면 hybrid.
- 위 기준은 **권고**이며, 18건 표본의 한계상 사용자가 더 보수적으로 결정할 수 있다.

---

## 7. Phase 3 — Shadow 구현

### 7.1 신 score 모듈

각 전략에 신 score 계산 함수를 추가하되, **기존 함수는 수정하지 않는다**:

```python
# closing_price/scanner.py
def _calculate_score(...) -> float:           # 기존, 운영 사용
    ...

def _calculate_score_v2(...) -> float:        # P2에서 결정된 신 공식
    ...
```

scanner는 두 score를 모두 계산하고, candidate를 정렬하는 데에는 **기존 score를 계속 사용**한다 (운영 영향 0). 신 score는 `context.shadow.score_v2` 키로 저장.

### 7.2 게이트 인터페이스

신규 모듈 `app/worker/trading/strategy/_shared/entry_gate.py`:

```python
@dataclass(frozen=True)
class GateDecision:
    passed: bool                  # block 모드: False면 진입 차단
    size_multiplier: float        # sizing/hybrid 모드: 1.0 = 전량, 0.5 = 절반, 0.0 = 차단과 동치
    reason: str                   # 로그/저장용
    triggered_rules: list[str]    # 어떤 임계값에 걸렸는지

def evaluate_entry_gate(
    *, strategy_type: str, context: dict, mode: Literal["block", "sizing", "hybrid"]
) -> GateDecision:
    ...
```

Phase 3에선 이 게이트를 **shadow로만** 호출한다 — 실제 매수 결정에 영향 주지 않고, 결과만 `context.shadow.gate` 키로 저장.

```jsonc
"shadow": {
  "score_v2": 72.4,
  "gate": {
    "mode": "hybrid",
    "passed": true,
    "size_multiplier": 0.5,
    "reason": "kosdaq weak (-1.1%) → halve",
    "triggered_rules": ["kosdaq_change_pct<-1.0:size=0.5"]
  }
}
```

### 7.3 수정 범위 (영향 한정)

- `scanner.py` (3개 전략): 신 score 계산 + `context.shadow.score_v2` 저장. 운영 정렬 키 변경 없음.
- `engine.py` (3개 전략): entry 결정 직전에 `evaluate_entry_gate(...)` 호출 후 결과를 `context.shadow.gate`에 기록. **실제 진입 여부는 기존 로직대로**.
- 신 score / 신 게이트 단위 테스트 (`tests/worker/trading/strategy/...`).

---

## 8. Phase 4 — Shadow 검증 → 정식 전환

### 8.1 검증 기준

Shadow 누적 50건 + α (또는 1~2주, 둘 중 늦은 시점) 도달 시 후행 비교. 표본 크기상 t-test 같은 통계 검정은 사용하지 않고, **효과 크기 + 부호 일관성**으로 합격 여부를 판단한다.

1. **신 score 정렬이 더 잘 가르는가** — 신·구 score 각각으로 상위 50% / 하위 50%로 나눠 평균 수익률을 비교. 다음 셋 모두 충족:
   - (부호) 신 score: 상위 평균 ≥ 하위 평균
   - (효과 크기) 신 score의 (상위 - 하위) ≥ +1.5%p
   - (대비) 신 score의 (상위 - 하위) ≥ 구 score의 (상위 - 하위) + 1.0%p
2. **신 게이트가 막은 종목의 실제 결과** — 게이트가 block 처리(또는 size_multiplier < 1.0 적용) 한 종목들의 실제 수익률을 통과군과 비교. 다음 모두 충족:
   - block 모드: 차단군 평균 ≤ 통과군 평균 - 2.0%p
   - sizing/hybrid 모드: size_multiplier 가중 시뮬레이션 시 전체 평균 수익률이 비가중 대비 +0.5%p 이상 개선
3. **회귀 안 함** — 신 게이트가 차단/축소한 종목 중 실제로는 상위 수익률 30%에 들었던 건수 ≤ 5.

3개 모두 합격 → 정식 전환. 하나라도 실패 → P2로 회귀하여 score 항목/게이트 변수/임계값 재검토.

> **주석**: 위 효과 크기 임계값(1.5%p / 1.0%p / 2.0%p / 0.5%p / 5건)은 P2에서 표본 분포를 본 후 미세 조정 가능. 단, 정식 전환 전에 사용자 합의 필요.

### 8.2 정식 전환

- scanner 정렬 키를 신 score로 교체.
- engine entry 결정에 게이트 결과 반영 (mode에 따라 block 또는 size 적용).
- 기존 `_calculate_score()` 제거 또는 `_v1` 보존 후 단계적 제거.
- spec 문서에 "Phase 4 종료 — 정식 전환 완료" 섹션 추가 commit.

---

## 9. 테스트 전략

| 레이어 | 대상 | 도구 |
|---|---|---|
| 단위 | `build_entry_context()` (전략별 dispatcher), 신 score 함수, `evaluate_entry_gate()` | pytest, fixture로 가짜 KIS 응답 + 가짜 score 입력 |
| 통합 | scanner→engine 흐름에서 `scan_detail.context`에 키가 모두 채워짐 | pytest + 임시 DB |
| 운영 검증 | mock 모드 1~2 거래일 후 SQL count로 누락/불일치 점검 | 운영 DB SQL |

신 score / 신 게이트 함수는 **순수 함수**로 작성 — DB · KIS API 의존성 없이 dict 입력 → 결과 dict 출력. 임계값 변경 시 단위 테스트만 갱신하면 된다.

---

## 10. 리스크 / 미해결

| 리스크 | 완화 |
|---|---|
| 18건 표본의 임계값 일반화 실패 | Shadow 1~2주로 50건+ 누적 후 정식 전환. 즉시 적용 안 함. |
| Shadow 누적 동안 운영 손실 지속 | 본 작업은 운영 손실 자체를 즉시 막지 않음. 별도 트랙으로 max_holdings 축소 또는 운영 일시 중단을 사용자가 결정할 수 있음 (본 spec 범위 밖). |
| `build_entry_context()`가 시장 시세 API를 매 candidate마다 호출하면 부하 | KOSPI/KOSDAQ 종가는 일중 1회만 갱신되므로 5~30분 메모리 캐시. 캐시 키는 `(date, market)`. |
| candidate phase의 ai 키 누락이 분석에서 혼란 | 키는 항상 존재(값은 null), 분석 스크립트에서 null-safe 처리. |
| `scan_detail.context`의 PostgreSQL 타입이 `json`(jsonb 아님)이라 `jsonb_pretty` 등 JSONB 함수 사용 불가 | 분석 SQL은 `::jsonb` 캐스팅 또는 `json_extract_path_text`로 우회. 별도 마이그레이션 안 함. |

---

## 11. Phase 별 산출물 / 게이트 요약

| Phase | 상태 | 산출물 | 사용자 게이트 | 운영 영향 |
|---|---|---|---|---|
| P0 | ✅ 완료 (merge `3e87671`) | scanner/engine 코드 변경, 신 헬퍼 모듈, 단위 테스트 | 운영 검증 SQL 결과 보고 후 진행 | 0 |
| P1 | ⏳ 대기 | 분석 스크립트, 마크다운 리포트 | 리포트 검토 후 진행 | 0 |
| P2 | ⏳ 대기 | spec 문서 업데이트 (결정사항 추가 commit) | **사용자 명시적 결정** | 0 |
| P3 | ⏳ 대기 | 신 score / 신 게이트 모듈, shadow 저장 | 운영 1~2일 검증 후 P4 카운트다운 시작 | 0 |
| P4 | ⏳ 대기 | 비교 리포트, 정식 전환 PR | **사용자 명시적 결정** | **있음** |
