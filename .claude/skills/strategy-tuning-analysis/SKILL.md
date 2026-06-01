---
name: strategy-tuning-analysis
description: auto-stock 전략별 실거래 성과·지표 유의성을 분석하고 docs/strategy-tuning.md를 갱신한다. "전략 분석", "전략별 손익 분석", "strategy-tuning 갱신", "지표 유의성", "어떤 지표가 손익과 상관있는지", "전략 튜닝 노트 업데이트", "전략 성과 점검" 같은 요청에 반드시 사용. 거래 데이터가 쌓였을 때, 게이트/파라미터 변경 전 근거가 필요할 때, 정기 성과 리뷰 때 트리거.
---

# 전략 튜닝 분석 (strategy-tuning.md 작성)

`docs/strategy-tuning.md`는 실거래 데이터를 근거로 **진입 게이트·파라미터를 어떻게 튜닝할지 판단하는 문서**다. 이 스킬은 실거래 데이터를 모아 그 문서를 전략별로 채우는 방법을 정의한다.

**이 문서의 목적은 단순 성과 기록이 아니다.** 실제로 손해/이득을 본 거래를 상세 분석해서 → ①**어떤 지표/파라미터를 바꾸면 손익이 개선될 것으로 기대되는지** 찾아내고 → ②그 **튜닝 조정점(실제 config 키 또는 코드 상수, 현재값→제안값)을 제안**하고 → ③**데이터로 기대 효과를 추정**하는 것이다. "승률 몇 %"로 끝내지 말고 항상 "그래서 무엇을 얼마로 바꾸면 얼마를 개선할 수 있는가"까지 간다.

핵심 원칙: **데이터가 말하게 하라.** 추측으로 튜닝을 권하지 말고, 표본과 방향성이 충분할 때만 조정점을 제안한다. 확신이 안 서면 "관찰됨, 표본 부족"으로 남긴다. 지표 값이 DB에 안 남아 분석 불가하면 **instrumentation gap(계측 부재)**으로 명시하고 "먼저 그 값을 로깅/저장하자"를 제안한다.

### 게이트를 4가지로 분류해 행동으로 잇는다 (이 문서의 최종 목적)

모든 게이트 분석은 아래 4분류 중 하나로 귀결돼야 하고, 각 분류는 **구체적 조치**로 이어진다:

| 분류 | 정의 | 데이터 신호 | 조치 |
|---|---|---|---|
| **① 헛수고** | 차단을 거의 안 하거나, 차단해도 손익 무관 | [G] 차단≈0, 또는 막힌 틱 forward가 0 근처/+ | **제거·완화 → 진입기회 확보** (candidate→entry 수율 낮은 스캘핑은 과차단이 전략을 굶긴다) |
| **② 유의미** | 막은 틱이 실제 손실(평균 −·손절도달↑), 또는 승/패를 단조로 가름 | 막힌 틱 forward −, [6] tercile 단조 | **유지·강화** (임계값 상향 등) |
| **③ 도입** | 손실을 가르는 패턴이 있는데 막는 게이트가 없음 | [6]·[R]·[5]에 패턴, 현 게이트 없음 | **신규 게이트 구현 → 손실 차단** |
| **④ 수정/미작동** | 게이트가 있으나 설정대로 안 먹음(버그·인메모리 리셋 등) | 설정값 vs 실제 동작 불일치 | **enforcement 수정** (예: 재진입 캡이 재시작 시 리셋 → DB 시드) |

"승률 몇 %"가 아니라 **"이 게이트는 4분류 중 무엇이고, 그래서 무엇을 제거/추가/수정하면 수익이 얼마 개선되나"**까지 간다.

## 작업 흐름

1. 분석 스크립트로 원자료 수집 (아래 "데이터 수집") — 손익·청산·재진입·게이트·지표 상관
2. 손실/이익이 어디에 몰렸는지 짚고, 그 패턴을 만드는 **튜닝 가능한 레버**를 찾는다
3. 레버를 **실제 config 키/코드 상수에 매핑**하고 현재값을 확인한다 (모르면 코드 검색)
4. 전략별로 5개 항목 작성 — 특히 4번에 **구체적 조정점 + 기대 효과**를 적는다
5. `docs/strategy-tuning.md` 갱신 (요약 표 + 전략별 섹션)
6. 게이트/파라미터를 실제로 바꿨다면 해당 전략 **변경 이력**에 한 줄 남김

## 데이터 수집

번들 스크립트 `scripts/analyze_strategy_pnl.py`를 운영 컨테이너에서 실행한다. FIFO 매수→매도 매칭으로 건별 순손익(수수료·세금 차감)을 계산하고, 청산사유·진입신호·시간대·지표 상관을 출력한다.

**반사실 도구 (전략별)**: scalping→`counterfactual_scalping.py`(틱 forward), pullback·closing_price·breakout→`counterfactual_daily.py`(일봉 재스캔, 라이브 config 로드). daytrading은 분봉 데이터 부족으로 반사실 불가 — `analyze_strategy_pnl.py`의 [GE]·[6]·[5]·[R] 상관분석까지만(§4는 "관찰됨/instrumentation gap"으로). swing(일봉)은 신규 발굴이면 `shadow_*.py`(→research.md).

```bash
# SSH 키 준비 (CLAUDE.local.md 참고)
scp -i /tmp/oracle_key .../scripts/analyze_strategy_pnl.py ubuntu@<oracle>:/tmp/
ssh -i /tmp/oracle_key ubuntu@<oracle> \
  "docker cp /tmp/analyze_strategy_pnl.py auto-stock-api:/app/ && \
   docker exec -w /app auto-stock-api python analyze_strategy_pnl.py --indicators"
# 끝나면 컨테이너/임시 파일 정리
```

출력 섹션:
- [1] 전략×모드별 손익, [2] 전략 통합 — 문서 1번(전략 요약)
- [3] 청산사유별 손익, [4] 진입신호 건수, [5] 시간대별 손익 — 손익 패턴
- **[R] 재진입 분석** — 같은 종목 반복 진입(round-trip)의 손익 구조. 진입횟수 버킷별 누적손익 + 진입 순번별(1번/2번/…/7번+) 기대값 + 다진입(4회+) 종목 누적. **주의: 재진입의 부호는 전략마다 다르다** — 스캘핑은 intraday 난타(깊을수록 손실), pullback/closing은 multi-day 분할(여러 날 같은 종목 매수가 이익일 수 있음). 순번별 기대값이 단조 하락이면 재진입 캡 후보, 단조 상승이면 캡 금지.
- **[G] 게이트 phase 분포** — 문서 2번(게이트 평가). candidate(후보) 대비 quality_block·entry_rejected·risk_block(차단) 비율로 게이트가 실제 거르는지 본다. 후보 대비 차단 0이면 미작동 게이트.
- **[GE] 게이트 효용성** — 문서 2번·조치 큐. entry_rejected 막힌 틱의 forward 수익률을 게이트별 집계(avg_fwd%·상승%·≤-0.6%·판정). 막은 틱 평균 −=②유의미(유지), +=①헛수고/과차단(완화 검토). 단순 forward라 청산룰 P&L 근사(정밀은 `counterfactual_scalping.py`).
- **[6] 지표 상관**(`--indicators`) — 문서 3번. candidate context를 **재귀 평탄화**해 `score_components.high_change_pct`·`trading_value`·`pullback_pct` 등 중첩 지표까지 추출. 각 지표는 승/패 평균 + tercile(저/중/고) 승률 + **경계값**을 출력한다. 경계값이 있으니 게이트 임계값(예: 0.12)과 비교 가능하고, tercile 승률로 단조 방향성(클수록 좋음/나쁨)을 본다.

스크립트가 주는 건 **원자료**다. 해석·판정은 사람/Claude이 한다. tercile 경계는 표본이 늘면 이동하므로, 문서에 적을 땐 경계값과 분석일을 함께 남긴다.

`--days N`은 최근 N일 **매도** 기준 손익만 본다(섹션 1·3·5). "오늘자" 요청이라도 게이트 평가([G])·지표 상관([6])은 하루 표본이 너무 얇으니 **누적 전체 표본**으로 평가하라 — 옵션 없이 한 번, 추세 비교가 필요하면 `--days`로 한 번 더 돌린다.

### 게이트 효용성 판정 (막힌 틱 forward) — ①헛수고 vs ②유의미 구분의 핵심

[G]는 "얼마나 막았나"만 본다. **"그 차단이 옳았나"**는 `scan_detail`의 `entry_rejected` 행에서 **막힌 틱의 forward 수익률**로 본다. 막힌 건 롱 진입이므로: 막은 틱이 평균적으로 **내렸으면 정당(②유의미)**, **올랐으면 과차단(①헛수고 후보)**. **`analyze_strategy_pnl.py`의 `[GE]` 섹션이 이 표를 자동 출력**하므로 보통 별도 쿼리 불필요. 아래는 그 로직(임시 점검·다른 조건 확인용, 읽기 전용·statement_timeout):

```sql
SELECT split_part(block_reason,'(',1) gate, count(*) n,
  round(avg((COALESCE(price_after_3m,price_after_2m,price_after_1m)-price_at_event)::numeric/price_at_event*100),3) avg_fwd_pct,
  round((count(*) FILTER (WHERE COALESCE(price_after_3m,price_after_2m,price_after_1m) > price_at_event)::numeric/count(*)*100),1) pct_up,
  round((count(*) FILTER (WHERE (COALESCE(price_after_3m,price_after_2m,price_after_1m)-price_at_event)::numeric/price_at_event <= -0.006)::numeric/count(*)*100),1) pct_sl_hit
FROM scan_detail
WHERE strategy_type='scalping' AND phase='entry_rejected'
  AND price_at_event>0 AND COALESCE(price_after_3m,price_after_2m,price_after_1m) IS NOT NULL
GROUP BY 1 HAVING count(*)>=30 ORDER BY 3;
```

해석: `avg_fwd_pct` 음수 + `pct_sl_hit` 높음(스캘핑 SL −0.6%대) = **정당(유지)**. `avg_fwd_pct` +이고 `pct_sl_hit` 낮음 = **과차단/헛수고 후보(완화 검토)**. **한계: 단순 forward 수익률이라 청산룰(TP/SL/timeout) P&L의 근사** — 정밀 검증은 `counterfactual_scalping.py`(아래). 그래도 게이트 간 상대 비교에는 충분하다. (이 쿼리를 매번 손으로 돌리는 게 번거로우면 `analyze_strategy_pnl.py`에 `[GE]` 섹션으로 스크립트화 고려.)

**execution-cost 게이트 주의 (저가주·유동성·체결강도)**: `low_price`·`volume_low`·`low_tick_rate` 등은 **슬리피지·체결비용을 막는 게이트**인데, [GE]·cf.py P&L은 그 비용을 빼고 계산한다. 따라서 **시뮬이 작은 +(예 +0.04~0.08%)여도 헛수고가 아니다** — 저가주 왕복 슬리피지(예 진입가 ~2000원이면 1틱 0.05%×왕복 ≈0.1%)가 그 엣지를 상쇄. 이런 게이트는 시뮬 +가 **슬리피지보다 확실히 클 때만** 완화 검토. (실제: 2026-05-22 low_price +0.08%/35%승, volume_low +0.04%/44%승 → 슬리피지로 상쇄, 유지 결론.) 반대로 second_pullback·below_vwap_day(+0.14~0.17%, 정상 유동성 종목)는 슬리피지가 작아 완화 적용.

### 게이트 작동 검증 (enforcement) — ④수정 게이트 탐지

게이트가 **config에 설정됐다고 실제로 작동하는 건 아니다.** 인메모리 카운터·재시작 리셋·키 이름 불일치 등으로 "설정만 되고 안 먹는" 경우가 있다(실제 사례: 재진입 캡 `max_daily_entries_per_stock=3`이 인메모리라 엔진 재시작 시 리셋 → 같은 종목 하루 9회 진입). **설정값과 실제 동작을 데이터로 대조**한다 — 예: 일일 캡이면 `trade`에서 종목·일자별 매수 성공 건수가 캡을 초과하는지 확인:

```sql
SELECT created_at::date d, stock_code, count(*) buys FROM trade
WHERE strategy_type='scalping' AND side='buy' AND status IN ('filled','simulated','unconfirmed')
  AND created_at >= now() - interval '7 days'
GROUP BY 1,2 HAVING count(*) > 3 ORDER BY 1 DESC, 3 DESC;
```

초과 행이 나오면 ④수정 게이트(enforcement 버그)로 분류한다.

### 스캘핑 임계값 카운터팩추얼 (`counterfactual_scalping.py`)

scalping 진입 임계값(호가 `imbalance_ratio`·구간 `range_position`)을 **"그 값으로 바꿨다면 손익이 어떻게 됐을지"** 청산룰 시뮬 P&L로 정량화하는 전용 스크립트. `analyze_strategy_pnl.py`와 같은 방식으로 운영 컨테이너에서 실행한다.

```bash
scp -i /tmp/oracle_key .../scripts/counterfactual_scalping.py ubuntu@<oracle>:/tmp/cf.py
ssh -i /tmp/oracle_key ubuntu@<oracle> \
  "docker cp /tmp/cf.py auto-stock-api:/app/cf.py && \
   docker exec -w /app auto-stock-api python cf.py"   # --days N / --mode mock|real 옵션
# 끝나면 컨테이너/임시 파일 정리
```

`scan_detail`의 scalping `signal`/`entry`/`signal_shadow` 행에서 틱 피처(context) + forward price(`price_after_1m/2m/3m`)를 끌어와, 신호별 청산룰(`tick_exit_rules.py`의 timeout/tp/sl/be_plus)을 재생해 가상 실현손익률을 라벨링한다. 출력: 모집단 N·커버리지, 현행 임계값 베이스라인(`imbalance_ratio≥1.3 AND range_position≤0.4`), 피처별 단변량 스윕표(★=최소 표본 충족 중 pnl_sum 최대), `imbalance × range_position` pairwise 그리드. 이 출력을 문서 **4번(튜닝 조정점 제안)**의 근거로 쓴다(예: "imbalance 1.3→1.5 시 건수 X, 시뮬 pnl_sum +Y").

방향별 데이터 요건 — **둘 다 데이터 축적이 전제**다:
- **tighten**(임계값 상향): 발사된 `signal`/`entry` 행으로 분석. 단, 피처 계측(scan_detail.context 저장)은 2026-05 도입분이라, 그 이전 행은 `context`가 JSON `null`이다. 라벨(forward price 존재) + 피처 동시 충족 행이 쌓여야 의미가 생긴다(도입 직후엔 0건일 수 있음 — 정상).
- **loosen**(near-miss 편입): `signal_shadow` 행 필요. 엔진의 near-miss 캡처가 배포된 뒤 수 주 축적돼야 한다.

한계(출력 풋노트에도 표기): ①라벨 커버리지 부분적(forward price는 `price_history` 의존, ~20-40%) → 저커버리지 결과는 참고용. ②intrabar 3포인트(60/120/180s) 근사 → 절대 P&L은 근사, **임계값 간 상대 비교가 유효**. ③실제 발화 신호 타입이 미저장이라 `primary_signal`을 context 피처로 역추론(청산 파라미터 선택에만 영향). 표본·커버리지가 얇으면 문서 4번에 "관찰됨, 데이터 더 필요"로만 남긴다.

### 일봉 전략 카운터팩추얼 (`counterfactual_daily.py`)

pullback·closing_price·breakout(오버나이트 일봉 전략)의 진입 임계값·청산룰(SL/TP/timeout)·사이징을 **일봉으로 반사실 시뮬**한다. 스캘핑과 달리 이 셋은 호가/체결강도가 필요 없어 진입 조건이 일봉 OHLCV로 100% 재구성된다. 청산은 "전일 종가 매수 → 익일 단일 바" 모델(갭=정확, 장중 SL우선 보수, 타임아웃=시가 프록시). KOSPI 마스터 상위 N(기본 200)을 2년치 일봉으로 재스캔해 표본을 확보하고, **베이스라인은 라이브 strategy_config(진입=config.scanner, 청산=exit_rules)를 로드**해 현재 운영값 기준으로 평가한다.

```bash
scp -i ~/.ssh/oracle_key .../scripts/counterfactual_daily.py ubuntu@<oracle>:/tmp/cfd.py
ssh -i ~/.ssh/oracle_key ubuntu@<oracle> \
  "docker cp /tmp/cfd.py auto-stock-api:/app/cfd.py && \
   docker exec -w /app auto-stock-api python cfd.py --universe 200"
# --strategy pullback|closing_price|breakout / --optimistic(상한밴드) / --start --end / 끝나면 정리
```

출력: 전략별 베이스라인(N·승률·net·청산사유) + 진입 임계값 스윕(★=최소표본 중 net합 최대) + **SL 스윕**("SL 튜닝 무의미" 가설 직접 검증) + **갭다운 노출 분포**(사이징 근거). 이 출력을 문서 **4번**의 근거로 쓴다. 기본은 보수 하한, `--optimistic`으로 상한을 같이 봐 밴드를 만든다.

한계: ①진입=완성 일봉(종가≈15:20 호가) 재구현 — 스캐너 장중 스냅샷과 미세 차이. ②장중 청산경로 근사(갭 정확, 그 외 보수). ③유니버스=마스터 상위N(과거 rank API 부재) — 게이트가 자기선택. ④동일 데이터 임계값 탐색 → 과적합, forward 확인 전 운영 금지. 표본·방향성 얇으면 §4에 "관찰됨, 데이터 더 필요".

## 문서 구조

문서 맨 위에 분석 일시(KST)를 한 줄로 두고, 그 아래 ①요약 표(전략·종결표본·승률·평균률·순손익·real별도), ②**게이트 조치 큐**(아래), 그다음 전략마다 5개 항목 순서로 쓴다. 분석일은 표에 컬럼으로 넣지 말고 상단 일시로 통일한다.

**게이트 조치 큐** — "지금 무엇을 해야 하는가"를 한눈에 보는 표. 전 전략의 게이트 제안을 4분류(①헛수고-제거 / ②유의미-강화 / ③도입 / ④수정)로 모아 `전략 | 게이트 | 분류 | 조치 | 상태`로 적는다. 상태는 `제안/구현중/배포됨-검증대기/완료/데이터대기/보류`. 이 표가 문서의 실행 인터페이스다 — 전략별 §4의 요약본이며, 사람이 여기만 봐도 다음 작업을 고를 수 있어야 한다.

### 1. 전략 요약
종결 표본(mock/real 분리), 승률, 평균 수익률/건, 순손익 합계. 수익원·손실원이 어디 몰렸는지 한 줄. **mock과 real을 반드시 분리**한다 — mock은 유령 체결·정산 지연으로 과대평가된다. real 0승 전략은 명시적으로 경고.

### 2. 진입 게이트 평가
현재 작동 중인 게이트(예: `high_change_max`, `min_trading_value`, 시간대 정지)가 의도대로 거르고 있는지. 스크립트 **[G]** phase 분포로 본다: candidate(후보) 대비 quality_block·entry_rejected·risk_block(차단)이 얼마나 잡히는지. 후보 대비 차단 0건이면 사실상 미작동 게이트(제거 후보).

### 3. 지표 ↔ 손익 상관관계 분석
진입 게이트에 쓰이는 지표 중 **승/패에 방향성이 보이는 것만** 적는다. 스크립트 **[6]**이 `score_components` 중첩 지표까지 평탄화해 승/패 평균 + tercile 승률 + 경계값을 준다. tercile이 단조(저→중→고로 승률이 일관 상승/하락)면 방향성이 있는 것.

상관을 적을 때 형식: `지표명: 저구간 승률 vs 고구간 승률 (경계값, 표본 N) → 방향(클수록 좋음/나쁨)`. 예: `고가변동률: 저 78% vs 고 29% (경계 0.15/0.18, 표본 26) → 클수록 나쁨`.

주의: tercile은 **단조성**을 봐야 한다. 저<중>고처럼 가운데가 튀면 비선형이거나 노이즈 — 표본 더 필요. 격차(승/패 평균 차이) %가 커도 tercile이 들쭉날쭉하면 신뢰하지 않는다. 표본 30건 미만은 `(표본 N, 참고용)`, 50건↑이라야 신뢰.

### 4. 튜닝 조정점 제안 (확신 전까지 작성 금지)
**이 문서의 핵심 산출물.** 1~3번·[R]·[5]에서 찾은 손익 동인을 **구체적 조정점**으로 적는다. 각 제안은 아래 4요소를 갖춰야 실행 가능하다:

1. **레버 → 실제 위치**: config 키(DB `strategy_config.config.*`, 즉시 변경 가능) 또는 코드 상수(파일:상수명, 배포 필요)인지 명시. 모르면 코드를 검색해 확인.
2. **현재값 → 제안값**: 예 `max_daily_entries_per_stock 0(무제한) → 3`.
3. **데이터 근거 + 기대 효과**: 어느 분석에서 나왔는지 + 적용 시 회피/개선 추정액. 예 "7회+ 진입 94round가 -40,821 → 3회 캡 시 4회+ 누적 -64,496 대부분 회피 기대".
4. **확신도**: 표본·단조성이 충분하면 "제안", 부족하면 3번에 "관찰됨, 표본 더 필요"로만.

작성 기준 — 각 제안을 **게이트 4분류**(상단 표)로 라벨링한다:
- **① 헛수고 → 제거·완화**: [G]에서 차단≈0(미작동)이거나, "게이트 효용성"에서 막힌 틱 forward가 0 근처/+(과차단). 제거 시 **진입기회 확보** 효과를 함께 적는다(예: "이 게이트가 candidate의 X%를 막는데 막은 틱 평균 +0.1% → 제거 시 진입 +N건 기대").
- **② 유의미 → 유지·강화**: 막힌 틱 forward −·손절도달↑, 또는 [6] tercile 단조. 임계값 상향 등 강화 조정점.
- **③ 도입 → 신규 구현**: [6]·[R]·[5]에 손실을 가르는 패턴이 있는데 막는 게이트가 없음. 어떤 조건의 게이트를 어디(파일/config)에 넣을지 + 회피 추정액.
- **④ 수정/미작동 → enforcement 수정**: "게이트 작동 검증"에서 설정값 vs 실제 동작 불일치. 무엇이 안 먹는지 + 고칠 위치(예: 인메모리→DB 시드).
- **instrumentation gap**: 핵심 지표가 DB에 안 남아 분석 불가하면 튜닝 제안 대신 "그 값을 먼저 저장하자". 데이터 없이 임계값 효과를 단정하지 않는다.

### 5. 전략 자체 평가
이 전략을 계속/축소/중단할지에 대한 종합 판단. real 표본 기준으로. "표본 부족이라 판정 보류"도 정당한 결론이다.

## 작성 시 주의 (auto-stock 도메인 지식)

- **mock vs real 괴리**: 가장 흔한 함정. 통합 수치만 보면 mock의 유령 수익이 real 손실을 가린다. 항상 real을 따로 본다.
- **scan_detail.context 주의**: entry phase는 `_restored` 마커가 섞여 raw 지표가 비어있을 수 있다. raw 지표는 candidate phase에서 가져온다.
- **breakout = closing_price 별칭**: 같은 엔진(engine_factory.py 매핑). 게이트는 연동되지만 거래는 별도 strategy_type으로 집계된다.
- **청산사유는 후행 신호**: vwap_exit·stop_loss가 100% 손실이어도, 그건 "이미 진 거래가 그 사유로 닫혔다"는 뜻. 청산 로직을 손대기 전에 **진입 품질 게이트**를 먼저 의심한다.
- **재진입 부호는 전략마다 반대**([R]): 스캘핑의 intraday 난타(같은 종목 하루 7~13회)는 손실 누적이지만, pullback은 같은 종목을 여러 날 종가에 분할매수하는 게 이익 패턴이다. 재진입 캡(`max_daily_entries_per_stock`)은 스캘핑엔 약, pullback엔 독이 될 수 있다. 순번별 기대값 단조성으로 판단.
- **튜닝 레버 위치(자주 쓰는 것)**: 재진입 캡 `config.max_daily_entries_per_stock`(DB, 0=무제한), 재진입 쿨다운 `TICK_CB_REENTRY_COOLDOWN_SEC`(코드 defaults.py), 손실연속 쿨다운 `tick_screening.loss_streak_cooldown_min`(DB), 스캘핑 호가 임계값 `IMBALANCE_RATIO_THRESHOLD`·구간하단 `RANGE_BOTTOM_THRESHOLD`(코드 tick_evaluator.py). config 키는 즉시, 코드 상수는 배포 필요 — 제안 시 구분해 적는다.
- **시간대 손익**: 매도 체결 KST hour 기준([5]). 특정 시간대만 수익/손실이면 진입 허용 시간대 조정의 근거. [G] phase 분포로 시간대 게이트 작동 여부가 안 보일 때(예: 점심 진입정지)는 [5]를 교차참조해 그 시간대 손익이 실제로 줄었는지 본다.
- 수치는 매 실행마다 조금씩 변한다(장중 신규 체결). 분석 시각을 문서에 남긴다.

## 기존 문서 갱신 규칙

- **본문(요약·게이트·지표·제안·평가)은 최신 분석 스냅샷으로 덮어쓴다.** 과거 수치와의 비교("33%→36%")를 본문에 섞지 말 것 — "지금 기준이 무엇인지" 모호해진다. 변화·진행은 변경 이력에만 남긴다.
- **문서 맨 위에 `분석 일시: YYYY-MM-DD HH:MM KST`를 항상 명시한다** (스크립트 출력의 "분석 시각"을 KST로). 본문 전체가 그 시점의 스냅샷임을 한눈에 알 수 있게 한다. 요약표에는 분석일 컬럼을 따로 두지 않는다(상단 일시로 통일).
- 게이트/파라미터를 바꾸면 해당 전략 **변경 이력**에 `날짜 + 변경 + 커밋해시 + 근거` 한 줄. 승률 추이 같은 시계열도 변경 이력에 적는다(예: "승률 추이: 05-18 49% → 05-21 39% → 05-22 37%").
- 표본이 작아 재검증 못 한 지표 상관은 본문에서 빼고, 필요하면 변경 이력에 `(YYYY-MM-DD 표본 N, 재검증 대기)`로 출처·시점만 남긴다.
- **게이트 조치 큐를 매 분석마다 갱신**한다: 새 제안 추가, 배포된 항목은 `배포됨-검증대기`→(다음 분석에서 효과 확인)→`완료`로 상태 전이, 헛수고로 판명돼 제거한 게이트는 큐에서 내리고 변경 이력에 기록.
