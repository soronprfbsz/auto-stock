# 전략 튜닝 노트

> **분석 일시: 2026-05-26 12:15 KST** (filled 599건, `analyze_strategy_pnl.py --indicators` + `counterfactual_scalping.py`)
> 본문(요약·게이트·지표·제안·평가)은 **위 일시의 스냅샷**이며, 매 실행 시 최신 내용으로 덮어쓴다. 시간에 따른 변화·과거 수치는 각 전략의 **변경 이력**에만 누적한다.
> **⚠️ 오늘 검증 결과: scalping 신규 게이트 enforcement 미작동.** 컨테이너에 신코드는 있으나(grep 확인) 069540이 post-restart(10:28~10:34) 4회 진입 + 신규 게이트(post_sell·max_daily_losses·loss_streak·reentry_cooldown) 차단 0건. CI deploy/이미지·config 주입 경로 깊은 점검 필요.

전략별 실거래 성과와 유의미 지표를 기록하는 살아있는 문서.
진입 게이트·파라미터를 **어떻게 튜닝할지 판단**하는 근거로 쓴다. `strategy-tuning-analysis` 스킬로 갱신한다.

## 작성 규칙
- 전략마다 5항목: ①전략 요약 ②진입 게이트 평가 ③지표↔손익 상관(재진입 포함) ④**튜닝 조정점 제안**(config 키/코드 상수 + 현재값→제안값 + 기대 효과, **확신 전까지 비움**) ⑤전략 자체 평가.
- **본문은 최신 분석 스냅샷으로 덮어쓴다** — 과거 비교는 변경 이력으로.
- 표본 30건 미만 = 참고용, 50건↑ = 신뢰. **mock/real 분리**.
- P&L = FIFO + 수수료·세금 차감. 게이트/파라미터 변경 시 **변경 이력**에 한 줄.

## 전략별 요약

| 전략 | 종결 표본 | 승률 | 평균률 | 순손익 | real 별도 |
|---|---|---|---|---|---|
| pullback | 28 (mock17/real11) | **64%** | +1.16% | **+102,500** | real 82% (+74K) |
| daytrading | 39 (mock22/real17) | 46% | +0.68% | **+10,055** | **real 53% (+3,730)** |
| breakout | 11 (mock7/real4) | 55% | +1.19% | -48,502 | real 25% (-161K) |
| closing_price | 25 (mock9/real16) | 44% | -0.39% | -21,517 | real 44% (-18K) |
| scalping | 200 (mock71/real129) | 36% | -0.25% | **-157,481** | **real 36% (-127K)** |
| swing | 0 (real1 미청산) | - | - | - | - |

## 게이트 조치 큐 (지금 무엇을 할지)

> 분류: ①헛수고-제거 / ②유의미-유지·강화 / ③도입 / ④수정·미작동. 각 전략 §4의 요약.

| 전략 | 게이트/레버 | 분류 | 조치 | 상태 |
|---|---|---|---|---|
| scalping | **scalping 신규 게이트 enforcement 점검** | ④수정(긴급) | 컨테이너에 신코드 있으나 069540 post-restart 4회 진입 + 신규 게이트 차단 0건. config 주입·instance·can_enter 호출 경로 deep debug | **검증 미통과**(2회 연속) |
| scalping | `max_daily_entries_per_stock` 캡 | ④수정 | DB 시드 enforcement(878fe7a) — 신코드 적용 후에도 069540 4회/일 | 디버그 필요 |
| scalping | `max_pullback_attempts_per_wave`(second_pullback) | ①헛수고 | cf.py +0.17%/건·52%승(n=63) → 완화 | 적용됨(5→10) — enforcement 점검 후 효과 검증 |
| scalping | `below_vwap_day`(`vwap_drop_block_pct`) | ①헛수고 | cf.py +0.14%/건·50%승(n=484) → 완화 | 적용됨(0.008→0.015) |
| scalping | `trend_gate_warmup_min` (시초가 30분 4게이트 skip) | ③도입 | day/5min_downtrend·strength_low·below_vwap_day 시초가 헛발동 | 적용됨(0→30) — 효과 검증 표본 부족 |
| scalping | `loss_streak`/`reentry` 분류·영속화 | ④수정 | tick_time_exit·no_momentum이 record_loss 누락 → classify_exit_reason | 적용됨(28f8181) — enforcement 점검 후 |
| scalping | `post_sell_cooldown_sec` | ③도입 | sell 후 N초 같은 종목 진입 금지 | 적용됨(0→300) — 차단 0건 확인 |
| scalping | `max_daily_losses_per_stock` | ③도입 | 일일 손실 누적 ≥N이면 진입 금지 (profit 리셋 없음) | 적용됨(0→2) — 차단 0건 확인 |
| scalping | `falling_knife` | ①헛수고(약) | cf.py +0.08%·43%(n=152) | 보류·관찰 |
| scalping | `low_price`·`volume_low` | ②유지 | 슬리피지 상쇄 | 완료(유지) |
| scalping | `IMBALANCE_RATIO_THRESHOLD` | ②유지 | cf.py 1.3 상향 미개선 | 관찰 |
| scalping | `exec_strength` 하한 | ③도입? | cf.py ≥~140서 +(46%, n=13) | 관찰(표본 작음) |
| pullback | `high_change_max` 0.20→0.18 | ②유의미 | 고 tercile 33%(저82/중75, n=28) | 제안(신뢰선 근접) |
| daytrading | `volume_ratio` 상한 | ②유의미 | 고 tercile 33%(저50/중70, n=31) → 고volume_ratio 차단 | 제안(신뢰선 근접) |
| daytrading | 14시 진입 | ③도입 | 14시 17%·-12,481(13시는 +개선) | 제안 |
| daytrading | quality 게이트 | ④미작동 | candidate 대비 차단≈0 | 제안 |
| daytrading | `not_enough_up_candles` | ①헛수고? | [GE] +0.20(n=44) | 데이터대기 |
| closing_price | `high_change_min` 0.12 | ②유의미 | 단조성 약함 | 보류 |

---

## scalping — 신코드 적용 후에도 enforcement 미작동, 손실 가속

### 1. 전략 요약
200건(mock 71 / real 129), 73승 127패 **36%**, -0.25%/건, **-157,481**. real 129건 47승82패 36%·**-127,007**. 손실은 `tick_stop_loss` **65건 -280,575**(건당 -4,317)에 압도적 집중, `tick_time_exit` 69건 25% -53,960, `tick_no_momentum` 10건 -15,480. 수익은 `tick_take_profit` 15건 +88,137·`tick_be_plus_exit` 38건 +93,553·`tick_trailing_stop` 3건 +10,844.

### 2. 진입 게이트 평가
candidate 34,098 대비 entry_rejected 74,730이 주 필터. signal 294 → entry 201. `signal_shadow` **897건**(loosen 모집단 빠르게 축적).

**⚠️ enforcement 검증 — 신코드 적용 후에도 미작동.** 트레이딩 엔진 컨테이너 ~10:15 KST 재시작. 컨테이너 내부 코드에 `classify_exit_reason`·`seed_loss_streaks`·`record_sell`·`max_daily_losses_per_stock`·`post_sell_cooldown`·`trend_gate_warmup_min` 마커 grep 확인 = **신코드 있음**. 그럼에도:
- **069540이 10:28~10:34에 4회 진입**(post-restart 6분 안에 4회) → 캡=3·post_sell_cooldown(5분) 모두 차단 못함.
- 027360은 5회지만 전부 pre-restart(09:36~10:00) = OLD 코드 구간이라 별개.
- entry_rejected에 `max_daily%`·`post_sell%`·`stock_loss_streak%`·`reentry_cooldown%` block_reason **차단 사유 0건** 오늘 전 구간.

원인 후보: (a) config 키 주입 실패(tick_screening 하위 키들이 메모리에 안 들어옴), (b) circuit_breaker instance가 record_entry/can_enter 경로별 다름, (c) seed 시점 race·예외 try/except 흡수, (d) can_enter가 호출 안 됨. **트레이딩 엔진 로그 직접 확인 필요** ("당일 진입 횟수 복원"·"연속손절·재진입·일일손실·매도시각 상태 복원"·"종목 연속 손절·일일 손실 cap·post_sell_cooldown 적용" 로그 + record_entry/can_enter 빈도).

**[GE] 게이트 효용성** (전체 기간): 정당 — not_market_leader(-0.39)·no_range_bottom(-0.15)·strength_low(-0.11)·day_downtrend(-0.08)·5min_downtrend(-0.04)·blacklisted(-0.08)·change_low(-0.05). 과차단 — second_pullback(+0.21)·below_vwap_day(+0.14)·falling_knife(+0.11)·low_price(+0.09)·volume_low(+0.01).

### 3. 지표 ↔ 손익 상관 (N=200)
- **재진입 분석([R]) — 핵심·악화 지속**: 1회 -13,672 / 2-3회 15round 33% -20,078 / **4-6회 44round 41% -50,298** / 7회+ 133round 36% -73,433. **다진입(4회+) 21종목 누적 -123,731**(이전 -119,889 → 추가 악화). **최대 재진입 18회**(↑). 캡 미작동을 강하게 시사.
- candidate 스캔 지표(volume_change_rate·change_rate) 방향성 없음.
- **카운터팩추얼(`cf.py`) — 라벨 209건/1,392 (15.0% 커버리지)**. 베이스라인(imbalance≥1.3 AND range≤0.4): 표본 점진 증가 중. imbalance 상향은 여전히 미개선.
- **시간대([5])**: 9시 39%·-60,150, 10시 45%·-24,213, 11시 31%·-30,465, 12~14시 전부 0%·-42,653.

### 4. 튜닝 조정점 제안
1. **enforcement deep debug (긴급, 1순위)**: 신규 게이트 5종 + 캡 = 6개 메커니즘 중 **0건 차단**. 컨테이너에 코드는 있으나 실 작동 안 함. 트레이딩 엔진 로그에서 시드·configure 로그 확인 → 안 떴으면 _load_config 또는 start() 경로 점검. 떴는데도 안 막으면 record_entry/can_enter 호출 경로(또는 인스턴스 일치) 점검. **이 디버그가 끝나기 전엔 다른 scalping 조정점 검증 불가.**
2. (적용 완료, 효과 검증 대기) second_pullback·below_vwap_day·warmup·classifier — enforcement 정상화 후 [GE]·[R]·시간대로 측정.
3. **호가 임계값 — 현행 유지(②)**: cf.py상 imbalance 1.3 상향 미개선.
4. (관찰) exec_strength 하한 강화 — `cf.py`서 ≥~140 양(+) 신호, 표본 더 필요.

### 5. 전략 자체 평가
누적 -157K로 **최대 손실, 가속 중**. 디플로이는 됐는데 enforcement가 안 먹는 상태 — 정상화 전엔 어떤 cooldown/캡도 데이터로 검증 불가. **1순위는 trading-engine 로그·instance·config 주입 점검**. 정상화 후 다음 거래일 결과로 4분류 4건 효과 일괄 검증.

**변경 이력**
- 2026-05-15 14일 분석으로 헛수고 게이트 7개 완화(가장 무용: `max_pullback_attempts_per_wave`).
- 2026-05-18 `max_daily_entries_per_stock=3` config 설정.
- 점심 진입정지(11:15~13:30) 게이트 추가(007c9fa).
- 2026-05-21 사이징 progressive·호가/구간 피처 저장 시작(2c67678).
- 2026-05-22 `signal_shadow` + cf.py 배포(8689ac0); `[GE]` 섹션 추가(1a152d1); below_ma5 stale 라벨 수정.
- 2026-05-22 cf.py 정밀검증: second_pullback +0.17% → `max_pullback_attempts_per_wave` 5→10; below_vwap_day +0.14% → `vwap_drop_block_pct` 0.008→0.015; low_price·volume_low → 슬리피지 상쇄로 유지; falling_knife → 보류.
- 2026-05-22 시초가 09:00-09:30 추세 4게이트 skip 도입(fe2af45, `trend_gate_warmup_min` 0→30).
- 2026-05-22 재진입 캡 미작동(인메모리 리셋) → DB 시드 enforcement 수정 배포(878fe7a).
- 2026-05-22 027360 아주IB투자(3회 진입·3회 손해) → `classify_exit_reason`(time_exit·no_momentum·be_plus·trailing 포함) + `seed_loss_streaks`/`seed_last_entry_ts` 영속화(28f8181).
- 2026-05-22 047040 대우건설(익절→손실→1초 재진입) → `post_sell_cooldown_sec`(0→300) + `max_daily_losses_per_stock`(0→2) 신규 게이트 도입(24c5b6d).
- **2026-05-26 — 그동안 적용한 신코드(6개 게이트)가 컨테이너에 들어있음 확인. 그런데도 069540 post-restart 4회 진입 + 모든 신규 게이트 차단 0건. enforcement 깊은 디버그 필요 — 1순위 액션.**
- 승률 추이: 2026-05-18 ~49% → 05-21 39% → 05-22 36% → 05-26 36% (정체·악화 지속).

---

## pullback (눌림목반등) — 최우수 유지, 신규 손절 2건으로 약화

### 1. 전략 요약
28건(mock 17 / real 11), 18승 10패 **64%**, +1.16%/건, **+102,500**. real 9승2패(**82%**, +74,406). 수익은 `분할익절 +5%` 9건 +309,749에 집중, 손실은 `손절 -4~10%` 8건 + `시간만료 11:00` 2건. 신규 `손절 -4.6%` 2건이 -70,600 추가.

### 2. 진입 게이트 평가
candidate 42 대비 quality_block 873로 강하게 거른다(정상). entry_rejected 10. **order_failed 32건** 주목 — 매수 주문 실패 잦음. already_holding 16.

### 3. 지표 ↔ 손익 상관 (N=28)
- **고가변동률(high_change_pct)**: 저 82% / 중 75% / 고 33% (경계 0.154/0.185) → **클수록 나쁨**, 고 tercile에서 급락.
- **거래대금(trading_value)**: 저 67% / 중 86% / 고 44% (경계 234억/463억) → 중 최우, 초고유동성(고) 불리.
- **재진입([R]) — 스캘핑과 정반대**: 진입1회 20%·-152,731 vs 4-6회 100%·+168,927 → **캡 금지**.

### 4. 튜닝 조정점 제안
- **`high_change_max` 0.20 → 0.18 강화** (확신, 신뢰선 근접): 고 tercile(≥0.185) 33% vs 저·중 75~82%. config 키 확인 후 즉시 적용.
- (캡 금지) `max_daily_entries_per_stock`는 pullback에 적용하지 말 것.

### 5. 전략 자체 평가
real 82%·누적 +102K로 **유지·비중 확대** 가치. 11시 진입(2건 -79,749)만 차단/감량하면 추가 개선 여지.

**변경 이력**
- 2026-05-13 진입 임계값 강화(`high_change_max=0.20` 등, 2496c4e).

---

## daytrading — real 흑자 확장(53%·+3,730)

### 1. 전략 요약
39건(mock 22 / real 17), 18승 21패 **46%**, +0.68%/건, **+10,055**. real 17건 9승8패(**53%**, +3,730) — 흑자 확대. 수익은 `partial_tp` 11건 +29,021·`full_tp` 3건 +28,074, 손실은 `vwap_exit` 12건 -28,911(0%)·`stop_loss` 5건 -22,341.

### 2. 진입 게이트 평가
candidate 2,505 대비 risk_block 61,474·entry_rejected 19,844가 주 필터. **quality_block 11건** — candidate 대비 거의 0, 품질 게이트 사실상 미작동.
[GE]: 대부분 정당(pullback_above_vwap -0.54·no_swing_formed -0.15·vwap_already_triggered -0.15·below_vwap -0.12·pullback_vol_high -0.08). **과차단**: not_enough_up_candles(+0.20, n=44), orb_already_triggered(+0.01, n=33).

### 3. 지표 ↔ 손익 상관 (N=31)
- **volume_ratio**: 저 50% / 중 70% / 고 33% (경계 2.05/3.50) → **고 tercile에서 급락**, 신뢰선 근접.
- **change_rate**: 저 55% / 중 70% / 고 30% (경계 0.059/0.076) → 단조에 가깝게 클수록 나쁨.
- **재진입([R]) — 양(+) 강화**: 진입1회 20%·-32,303 vs 4-6회 75%·+27,054. 순번 단조 상승(1번 -758 → 4번 +3,697) → **캡 금지**.
- **시간대([5])**: 12시 +14,608, **13시 33%·+811(개선)**, **14시 17%·-12,481(손실 집중)**, 15시 60%·+3,489.

### 4. 튜닝 조정점 제안
- **고 volume_ratio·고 change_rate 진입 억제 검토** (②, 신뢰선 근접): 둘 다 고 tercile 30~33% vs 저·중 50~70%. 상한 또는 감점 강화.
- **14시 진입 제한 검토** (③): 13시 개선됐고 14시만 손실 집중 → 14시 한정 차단.
- (보류) quality 게이트 재설계 — candidate 대비 차단 0.
- (관찰) `not_enough_up_candles` cf.py 정밀검증 후 판단.

### 5. 전략 자체 평가
real 53%·+3,730으로 **흑자 확장 중**. volume_ratio·14시 손질로 굳히기 가능. 비중 유지.

**변경 이력**
- 2026-05-15 거래량비율 시간정규화(RVOL-TOD, 718efe5).
- 2026-05-21 사이징 `calculate_quantity_progressive` → real 표본 5→17로, 0승→53% 흑자.

---

## closing_price (Dante Core) — 정체

### 1. 전략 요약
25건(mock 9 / real 16), 11승 14패 **44%**, -0.39%/건, -21,517. real 16건 7승9패(**44%**, -18,367). 신규 종결 없음.

### 2. 진입 게이트 평가
candidate 54 대비 quality_block 864로 강하게 거른다(정상). entry_rejected 116, capital_block 115.

### 3. 지표 ↔ 손익 상관 (N=25)
- **고가변동률(high_change_pct)**: 저 33% / 중 50% / 고 50% (경계 0.126/0.174) → 방향 유지되나 단조성 약함.

### 4. 튜닝 조정점 제안
- (보류) `high_change_min 0.12` 유지하며 표본 축적.

### 5. 전략 자체 평가
real 44%·-18K. 판정 보류·표본 축적.

**변경 이력**
- 2026-05-18 `high_change_min` 0.07→0.12(f247d8b). → real 추이 33%→36%→44%.

---

## breakout (종가돌파) — real 첫 익절(시간만료), 손실 대부분 손절

### 1. 전략 요약
11건(mock 7 / real 4), 6승 5패 **55%**, +1.19%/건, -48,502. real 4건 1승3패(**25%**, -160,834). real 첫 익절 신규 — `시간만료 10:00 pnl=0.7%` 1건 +7,186. mock `분할익절 +8%` 1건이 +142,097로 편중.

### 2. 진입 게이트 평가
candidate 31 대비 quality_block 888로 강하게 거른다(정상). entry_rejected 17, capital_block 98.

### 3. 지표 ↔ 손익 상관 (N=11, 참고용)
- trading_value 저 0% / 중 75% / 고 100% (n=11) → "낮으면 전패" 강화, 거래대금이 결정적일 가능성. 표본 작음.
- volume_ratio 저 25% / 중 60% / 고 100% (n=11) → 동일 방향.

### 4. 튜닝 조정점 제안
- (관찰) trading_value·volume_ratio 단조 양(+) 패턴 — `min_trading_value`/`min_volume_ratio` 강화 검토. 표본 N=11이라 신뢰선 미만, 추가 축적 후 판정.

### 5. 전략 자체 평가
real 25%·-161K. 첫 익절 발견됐으나 손실 여전. `closing_price` 엔진 별칭. 비중 보수적, 판정 보류·표본 축적.

**변경 이력**
- (closing_price 엔진과 공유) 2026-05-18 `high_change_min` 0.07→0.12.

---

## swing — 거래 이력 거의 없음

real 매수 1건(주요사항보고서 트리거) 미청산. 종결 표본 0. quality_block 24/candidate 26으로 게이트는 동작. 분석 보류.
