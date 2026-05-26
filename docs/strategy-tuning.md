# 전략 튜닝 노트

> **분석 일시: 2026-05-22 19:55 KST** (장 마감 후, filled 559건, `analyze_strategy_pnl.py --indicators` + `counterfactual_scalping.py`)
> 본문(요약·게이트·지표·제안·평가)은 **위 일시의 스냅샷**이며, 매 실행 시 최신 내용으로 덮어쓴다. 시간에 따른 변화·과거 수치는 각 전략의 **변경 이력**에만 누적한다.
> 오늘 적용한 scalping config 3건(캡 enforcement 수정 878fe7a / second_pullback 5→10 / below_vwap_day 0.008→0.015)은 **다음 거래일 2026-05-26(화)부터 효과** (05-23 토·24 일·25 공휴일 휴장, 프로젝트 `is_kr_business_day` 확인) — 아래 scalping 데이터는 아직 변경 전 기준.

전략별 실거래 성과와 유의미 지표를 기록하는 살아있는 문서.
진입 게이트·파라미터를 **어떻게 튜닝할지 판단**하는 근거로 쓴다. `strategy-tuning-analysis` 스킬로 갱신한다.

## 작성 규칙
- 전략마다 5항목: ①전략 요약 ②진입 게이트 평가 ③지표↔손익 상관(재진입 포함) ④**튜닝 조정점 제안**(config 키/코드 상수 + 현재값→제안값 + 기대 효과, **확신 전까지 비움**) ⑤전략 자체 평가.
- **본문은 최신 분석 스냅샷으로 덮어쓴다** — "33%→36%" 같은 과거 비교는 본문에 남기지 말고 변경 이력으로 옮긴다. 문서 상단 분석 일시로 "언제 기준인지"를 항상 알 수 있게 한다.
- 지표 상관은 "승/패에 단조 방향성이 보이는 것"만 적는다. tercile 가운데가 튀면 노이즈로 보고 결론 보류.
- 표본 30건 미만 = 참고용, 50건↑ = 신뢰. **mock/real 분리** (mock은 유령 체결로 과대평가).
- P&L = FIFO 매칭 + 수수료·세금 차감 순손익(원). tercile 경계는 표본 증가 시 이동하므로 경계값을 함께 남긴다.
- 게이트/파라미터를 바꾸면 해당 전략 **변경 이력**에 한 줄(날짜 + 변경 + 커밋 + 근거).

## 전략별 요약

| 전략 | 종결 표본 | 승률 | 평균률 | 순손익 | real 별도 |
|---|---|---|---|---|---|
| pullback | 26 (mock17/real9) | **65%** | +1.30% | **+136,571** | real 89% (+108K) |
| daytrading | 38 (mock22/real16) | 45% | +0.64% | **+7,110** | **real 50% (+785)** |
| breakout | 10 (mock7/real3) | 50% | +1.27% | -55,688 | **real 0승3패** (-168K) |
| closing_price | 25 (mock9/real16) | 44% | -0.39% | -21,517 | real 44% (-18K) |
| scalping | 184 (mock71/real113) | 36% | -0.25% | **-142,437** | **real 36% (-111,963)** |
| swing | 0 (real1 미청산) | - | - | - | - |

## 게이트 조치 큐 (지금 무엇을 할지)

> 분류: ①헛수고-제거 / ②유의미-유지·강화 / ③도입 / ④수정·미작동. 각 전략 §4의 요약. 상태로 다음 작업을 고른다.

| 전략 | 게이트/레버 | 분류 | 조치 | 상태 |
|---|---|---|---|---|
| scalping | `max_daily_entries_per_stock` 캡 | ④수정 | 인메모리 리셋 → DB 시드로 enforcement 수정 | **검증 미통과**(878fe7a 배포·instance 정상이나 05-22도 036540 7회 등 초과 → 오늘 세션엔 신코드 미적용 정황. 05-26 확정가동 후 재검증) |
| scalping | `max_pullback_attempts_per_wave`(second_pullback) | ①헛수고 | cf.py +0.17%/건·52%승(n=63) → 완화 | **적용됨**(5→10, 효과 05-26) |
| scalping | `below_vwap_day`(`vwap_drop_block_pct`) | ①헛수고 | cf.py +0.14%/건·50%승(n=484) → 완화 | **적용됨**(0.008→0.015, 효과 05-26·진입량↑ 모니터링) |
| scalping | `falling_knife` | ①헛수고(약) | cf.py +0.08%·43%승(n=152). 마진 얇음·낙폭보호 | 보류·관찰 |
| scalping | `low_price`·`volume_low` | ②유지 | cf.py 시뮬 + 작고 슬리피지가 상쇄 | 완료(유지) |
| scalping | 인트라데이 추세 게이트(no_range_bottom·strength_low·day/5min_downtrend 등) | ②유의미 | [GE] 막은 틱 평균 −(전체 기간). 09:00~09:30은 별도 행(warmup skip) | 완료(유지, warmup 외) |
| scalping | 시초가 추세 게이트 warmup skip(`trend_gate_warmup_min`) | ③도입 | **09:00~09:30 한정 cf.py 정밀검증: day_downtrend(+0.83%·81%TP, n=32)·strength_low(+0.28%·52%, n=128)·below_vwap_day(+0.20%·48%, n=61)·5min_downtrend(+0.18%·46%, n=24) 모두 시뮬 + → 시초가 후 30분간 4게이트 skip** | **적용됨**(커밋 fe2af45 + config 0→30, 효과 다음 거래일 재시작) |
| scalping | `IMBALANCE_RATIO_THRESHOLD` | ②유지 | cf.py 1.3 상향 미개선(★≈1.39) | 관찰(표본 작음) |
| scalping | `exec_strength` 하한 | ③도입? | cf.py ≥~140서 + (46%, n=13) | 관찰(표본 작음) |
| scalping | `loss_streak`/`reentry` 쿨다운 분류·영속화 | ④수정 | (1) time_exit·no_momentum·be_plus·trailing이 record_loss/profit 매칭 밖이라 streak 갱신 누락(027360 아주IB투자 2026-05-26 3회 진입·3회 손해 사례) → classify_exit_reason 분류기로 확장. (2) 인메모리 streak·last_entry → DB sell trade 역순 walk·last buy로 시드 영속화 | **적용됨**(커밋 28f8181, 효과 다음 거래일 재시작) |
| scalping | `post_sell_cooldown_sec` (신규) | ③도입 | 같은 종목 매도 후 N초간 진입 금지(sell 시각 기준, reentry_cooldown(buy 기준)과 직교). 047040 대우건설 1초 만의 sell→buy 패턴 차단 | **적용됨**(코드 24c5b6d, config 0→300, 효과 다음 거래일) |
| scalping | `max_daily_losses_per_stock` (신규) | ③도입 | 일일 손실 누적 ≥N이면 진입 금지(profit으로 리셋 안 됨, streak와 별개). 익절→손실→재진입→손실 같은 누적 손실 패턴 차단 | **적용됨**(코드 24c5b6d, config 0→2, 효과 다음 거래일) |
| pullback | `high_change_max` 0.20→0.18 | ②유의미 | 고 tercile 29% → 강화 | 제안 |
| daytrading | `volume_ratio` 상한 | ②유의미 | 고 tercile 25%(저50/중70, n=30) → 고volume_ratio 감점/차단 강화 | 제안(신뢰선 근접) |
| daytrading | 14시 진입 | ③도입 | 14시 17%·-12,481(13시는 +로 개선) → 14시만 제한 | 제안(진입시각 재분석) |
| daytrading | quality 게이트 | ④미작동 | candidate 대비 차단≈0 → 재설계 | 제안 |
| daytrading | `not_enough_up_candles` | ①헛수고? | [GE] +0.20(n=44) → 완화 검토 | 데이터대기(cf.py) |
| closing_price | `high_change_min` 0.12 | ②유의미 | 방향 맞으나 단조성 약함 | 보류 |

---

## scalping — 최대 손실원·악화 지속. 캡 enforcement 검증 미통과, 완화 3건 효과는 05-26부터

### 1. 전략 요약
184건(mock 71 / real 113), 67승 117패 **36%**, -0.25%/건, **-142,437**. real 113건 41승72패 36%·**-111,963**. 손실은 `tick_stop_loss` **61건 -259,964**(건당 -4,262)에 압도적 집중, `tick_time_exit` 62건 26% -44,749, `tick_no_momentum` 10건 -15,480. 수익은 `tick_take_profit` 15건 +88,137·`tick_be_plus_exit` 33건 +78,775. 작은 익절 vs 큰 손절 비대칭이 구조적 손실원.

### 2. 진입 게이트 평가
candidate 32,984 대비 entry_rejected 72,079가 주 필터. signal 261 → entry 184. `signal_shadow` **631건**(loosen 모집단 축적 중).

**재진입 캡 enforcement — 검증 미통과**: 캡=3 + DB 시드 수정(878fe7a) 배포. 진입 경로(`tick_entry`)가 쓰는 브레이커는 엔진이 시드하는 인스턴스와 동일 확인(코드 정상). 그러나 **05-22도 036540 7회(09:01~13:55), 092200 4회(~14:37), 046970·050890 6회 등 캡 초과** — 오후까지 이어진 걸 보면 엔진이 장중 여러 번 재시작(인메모리 리셋)했고 **신코드(878fe7a)가 오늘 세션엔 실효 적용 안 된 정황**. 05-26 확정가동 후 종목·일자별 진입 ≤3 유지되는지 재검증.

**[GE] 게이트 효용성** (막은 틱 forward): 정당(평균 −) — not_market_leader(-0.40)·no_range_bottom(-0.15)·strength_low(-0.11)·day_downtrend(-0.08)·5min_downtrend(-0.04)·blacklisted(-0.08)·change_low(-0.05). 과차단(평균 +) — second_pullback(+0.21)·below_vwap_day(+0.14)·falling_knife(+0.11)·low_price(+0.09)·volume_low(0.00). second_pullback·below_vwap_day는 cf.py 검증 후 완화 적용, low_price·volume_low는 슬리피지로 유지, falling_knife 보류.

### 3. 지표 ↔ 손익 상관 (N=184)
- **재진입 분석([R]) — 핵심·악화**: 1회 -8,012 / 2-3회 13round 31% -14,536 / **4-6회 42round 33% -73,740** / 7회+ 121round 38% -46,149. 순번 1~7번+ 전 구간 음. **다진입(4회+) 20종목 누적 -119,889**(11:24 -91,869 → 더 악화). 최대 재진입 14회. → 캡 enforcement가 1순위 레버인 이유.
- candidate 스캔 지표(volume_change_rate·change_rate) 방향성 없음(tercile 평탄).
- **카운터팩추얼(`cf.py`) — 라벨 171건/1076 (15.9%), real only**. 베이스라인(imbalance≥1.3 AND range≤0.4): n=17, 35%, pnl_sum -0.0256. 초기 스윕(표본 작음·참고): imbalance 1.3 상향 미개선(★≈1.39), exec_strength ≥~140서 + 신호.
- **시간대([5])**: 9시 41%·-53,408, 10시 44%·-15,911, 11시 31%·-30,465, 12~14시 전부 0% 승률(13시 -11,362·14시 -19,548).

### 4. 튜닝 조정점 제안
1. **재진입 캡 enforcement (수정 배포·검증 미통과)**: instance 정상이나 오늘 세션에 신코드 실효 적용 안 됨(05-22 캡 초과 지속). 05-26 확정가동 후 효과 확인 — 안 되면 deploy/restart 경로 또는 시드 타이밍 재조사. 기대: 4회+ 재진입 -119,889 대부분 차단.
2. **[GE] 과차단 게이트 완화 (①헛수고) — 적용 완료**: second_pullback `max_pullback_attempts_per_wave` 5→10, below_vwap_day `vwap_drop_block_pct` 0.008→0.015 (둘 다 cf.py 청산룰 시뮬 +0.14~0.17%/건). 효과 05-26부터, 진입량·손익 모니터링. falling_knife는 보류.
3. **호가 임계값 — 현행 유지(②)**: cf.py상 imbalance 1.3 상향 미개선. range_position·exec_strength는 표본 더 축적 후 재판정.
4. **연속손절·재진입 쿨다운 영속화 (후보)**: 인메모리라 재시작 리셋 → #1과 동일 방식 영속화.

### 5. 전략 자체 평가
누적 -142K로 **최대 손실 전략, 악화 지속**. 1차 관문은 캡 enforcement 실효(05-26 검증) + 완화 3건 효과. 모두 적용·검증된 뒤 재평가하고, 양(+)전환 안 되면 new-scalping(별도) 전환 검토.

**변경 이력**
- 2026-05-15 14일 분석으로 헛수고 게이트 7개 완화(가장 무용: `max_pullback_attempts_per_wave`).
- 2026-05-18 `max_daily_entries_per_stock=3` config 설정.
- 점심 진입정지(11:15~13:30) 게이트 추가(007c9fa).
- 2026-05-21 사이징 progressive 소스 변경(nrcvb_buy_amt); 호가/구간 피처 scan_detail 저장 시작(2c67678).
- 2026-05-22 `signal_shadow` 캡처 + `counterfactual_scalping.py` 배포(8689ac0); `[GE]` 섹션 추가(1a152d1); 프론트 stale 라벨 수정.
- 2026-05-22 재진입 캡 미작동(인메모리 리셋) 발견 → DB 시드 수정 배포(878fe7a). **검증 미통과**(05-22도 캡 초과 지속, 신코드 세션 미적용 정황).
- 2026-05-22 cf.py 정밀검증: second_pullback +0.17%(n=63) → `max_pullback_attempts_per_wave` 5→10 완화; below_vwap_day +0.14%(n=484) → `vwap_drop_block_pct` 0.008→0.015 완화; low_price·volume_low → 슬리피지 상쇄로 유지; falling_knife → 보류.
- 2026-05-22 카운터팩추얼 라벨 0→171건(15.9%). imbalance 1.3 상향 미개선 → 상향 제안 철회.
- 2026-05-26 시초가 09:00~09:30 차단 사유 분석 → 직접 원인은 `low_tick_rate`(전체 차단의 55%, warmup 윈도우 채워지기 전 발동, [GE]상 -0.14%로 약 정당). 그러나 같은 시간대에서 **day_downtrend·5min_downtrend·strength_low·below_vwap_day가 모두 막은 틱 청산룰 시뮬 +(과차단)** → 시초가 warmup 데이터 부족 헛발동. **`trend_gate_warmup_min` 신규 도입(tick_evaluator + config) 0→30 적용**(커밋 fe2af45). 시초가 후 30분간 4게이트 skip, 효과 다음 거래일 재시작 후.
- 2026-05-26 027360 아주IB투자 사례(3회 진입·3회 손해) 조사 → engine `_on_exit_result`가 `stop_loss`·`take_profit` 부분 매치만 사용해 **tick_time_exit·tick_no_momentum·tick_be_plus·tick_trailing이 record_loss/profit 호출 누락** → 연속손절 streak이 갱신 안 돼 cooldown(2회 15분, 3회 30분) 사실상 무력화 확인. **`classify_exit_reason` 분류기 도입 + `seed_loss_streaks`/`seed_last_entry_ts`로 영속화(엔진 재시작 시 오늘 sell trade 역순으로 streak 복원)**(커밋 28f8181). 효과 다음 거래일 재시작 후.
- 2026-05-26 047040 대우건설 사례(익절→손실→1초 만에 재진입) → 기존 cooldown으론 못 막는 패턴 확인(reentry_cooldown=buy 기준이라 sell 직후 통과, loss_streak=profit으로 리셋, cap=3은 4회째부터). **신규 2 게이트 도입**: `post_sell_cooldown_sec`(매도 후 N초 진입 금지, sell 기준) + `max_daily_losses_per_stock`(profit 리셋 없는 누적 손실 cap). 코드 24c5b6d 배포 + config 300·2 적용. 효과 다음 거래일.
- 승률 추이: 2026-05-18 ~49% → 05-21 39% → 05-22 36%(누적 악화).

---

## pullback (눌림목반등) — 최우수

### 1. 전략 요약
26건(mock 17 / real 9), 17승 9패 **65%**, +1.30%/건, **+136,571**. real 8승1패(89%, +108,477). 수익은 `분할익절 +5%` 9건 +309,749에 집중, 손실은 `손절 -4~10%` + `시간만료 11:00` 2건.

### 2. 진입 게이트 평가
candidate 42 대비 quality_block 873로 강하게 거른다(정상). entry_rejected 10. **order_failed 32건** 주목 — 매수 주문 실패가 잦다(체결 인프라/유동성 점검). already_holding 16.

### 3. 지표 ↔ 손익 상관 (N=26)
- **고가변동률(high_change_pct)**: 저 78% / 중 80% / 고 29% (경계 0.151/0.185) → **클수록 나쁨**, 단조성 뚜렷.
- **거래대금(trading_value)**: 저 70% / 중 75% / 고 50% → 초고유동성 약간 불리(약한 방향성).
- **재진입([R]) — 스캘핑과 정반대**: 진입1회 20%·-152,731 vs 4-6회 100%·+168,927. 여러 날 종가 분할매수가 이익 패턴 → **재진입 캡 금지.**

### 4. 튜닝 조정점 제안
- **`high_change_max` 0.20 → 0.18 강화 검토** (확신). 고 tercile(≥0.185) 29% vs 저·중 78~80%. config 키 확인 후 즉시 적용 가능.
- (캡 금지) `max_daily_entries_per_stock`는 pullback에 적용하지 말 것.

### 5. 전략 자체 평가
real 89%·누적 +136K로 **유지·비중 확대** 가치. 11시 진입(2건 전부 손실, -79,749)만 차단/감량하면 추가 개선 여지.

**변경 이력**
- 2026-05-13 진입 임계값 강화(`high_change_max=0.20` 등, 2496c4e). → 이후 real 89% 승률로 효과 확인.

---

## daytrading — real 흑자 전환(50%). volume_ratio 역방향·14시 손실이 다음 레버

### 1. 전략 요약
38건(mock 22 / real 16), 17승 21패 **45%**, +0.64%/건, **+7,110**. real 16건 8승8패(**50%**, +785) — 손익분기 돌파. 수익은 `partial_tp` 10건 +26,076·`full_tp` 3건 +28,074, 손실은 `vwap_exit` 12건 -28,911(0%)·`stop_loss` 5건 -22,341.

### 2. 진입 게이트 평가
candidate 2,237 대비 risk_block 34,730·entry_rejected 19,807이 주 필터. 그러나 **quality_block 11건** — candidate 대비 거의 0, 품질 게이트 사실상 미작동.
[GE]: 대부분 정당(막은 틱 평균 −) — pullback_above_vwap -0.54·no_swing_formed -0.15·vwap_already_triggered -0.15·below_vwap -0.12·pullback_vol_high -0.08. **과차단 의심**: not_enough_up_candles(+0.20, n=44), orb_already_triggered(+0.01, n=33).

### 3. 지표 ↔ 손익 상관 (N=30)
- **volume_ratio**: 저 50% / 중 70% / 고 25% (경계 2.05/3.50) → **고 tercile에서 급락(역방향)**. 단조성은 약하나 고구간이 명확히 저조 → 고volume_ratio(과열 거래량) 진입이 불리. 표본 30으로 신뢰선 근접.
- change_rate 저 55% / 중 60% / 고 33% (경계 0.059/0.077) → 약한 "클수록 나쁨", 중간 튐.
- **재진입([R]) — 양(+)**: 진입1회 20%·-32,303 vs 4-6회 62%·+21,496. 순번 단조 상승(1번 -758 → 4번 +4,073) → **캡 금지**.
- **시간대([5])**: 12시 +14,608, **13시 33%·+811(개선)**, **14시 17%·-12,481(손실 집중)**, 15시 60%·+3,489.

### 4. 튜닝 조정점 제안
- **고 volume_ratio 진입 억제 검토** (②, 신뢰선 근접): 고 tercile(≥~3.5) 25% vs 저·중 50~70%. volume_ratio 상한 또는 감점 강화. 50건↑에서 확정.
- **14시 진입 제한 검토** (③): 13시는 +로 개선됐고 14시(17%·-12,481)만 손실 → 14시 한정 차단. 진입 시각 기준 재분석 필요.
- (보류) quality 게이트 재설계 — candidate 대비 차단 0이라 가점만. 무엇을 거를지 정의 필요.
- (관찰) `not_enough_up_candles` [GE] 과차단 의심 → cf.py 정밀검증 후 판단.

### 5. 전략 자체 평가
real 50%·+785로 **손익분기 돌파**. volume_ratio 역방향·14시 손실만 손질하면 양(+) 굳히기 가능. 비중 유지하며 표본 확대.

**변경 이력**
- 2026-05-15 거래량비율 시간정규화(RVOL-TOD)로 오전장 후보 0건 해소(718efe5).
- 2026-05-21 사이징 `calculate_quantity_progressive`(주문가능금액 × allocation_pct). → real 표본 5→16, 0승→**50% 흑자전환**(2026-05-22).

---

## closing_price (Dante Core) — 정체

### 1. 전략 요약
25건(mock 9 / real 16), 11승 14패 **44%**, -0.39%/건, -21,517. real 16건 7승9패(**44%**, -18,367). 손실은 `손절 -5~9.7%`·`시간만료 9:30`(익일 청산), 수익은 `익절 5~9.6%`만.

### 2. 진입 게이트 평가
candidate 54 대비 quality_block 864로 강하게 거른다(정상). entry_rejected 116, capital_block 115(자금 부족 차단 잦음).

### 3. 지표 ↔ 손익 상관 (N=25)
- **고가변동률(high_change_pct)**: 저 33% / 중 50% / 고 50% (경계 0.126/0.174) → "≥12%일수록 좋음" 방향 유지되나 중·고 동률로 **단조성 약함**.
- trading_value·volume_ratio 방향성 미약.

### 4. 튜닝 조정점 제안
- (보류) `high_change_min 0.12` 방향은 맞으나 추가 강화 확신 부족. 유지하며 표본 축적.

### 5. 전략 자체 평가
real 44%·-18K. `시간만료 9:30` 익일 청산 손실 반복 → 진입 측 게이트가 더 시급. 판정 보류·표본 축적.

**변경 이력**
- 2026-05-18 `high_change_min` 0.07→0.12(f247d8b). → real 승률 추이 33%→36%→44%, 완만한 개선.

---

## breakout (종가돌파) — real 전패, 표본 부족

### 1. 전략 요약
10건(mock 7 / real 3), 5승 5패 50%, +1.27%/건이나 -55,688. **mock 71%(+112,332)** vs **real 0승3패(-168,020)**. mock `분할익절 +8%` 1건이 +142,097로 편중.

### 2. 진입 게이트 평가
candidate 31 대비 quality_block 888로 강하게 거른다(정상). entry_rejected 17, capital_block 98. already_holding 3,646은 보유종목 재스캔.

### 3. 지표 ↔ 손익 상관 (N=10, 참고용)
- trading_value·volume_ratio "낮으면 전패" 경향이나 **N=10으로 결론 불가**.

### 4. 튜닝 조정점 제안
- (비움) 표본 10건, 작성 안 함.

### 5. 전략 자체 평가
real 3건 전부 손절(-168K). `closing_price` 엔진 별칭. **표본 부족 + real 전패 → 비중 보수적, 판정 보류**.

**변경 이력**
- (closing_price 엔진과 공유) 2026-05-18 `high_change_min` 0.07→0.12.

---

## swing — 거래 이력 거의 없음

real 매수 1건(주요사항보고서 트리거) 미청산. 종결 표본 0. quality_block 24/candidate 26으로 게이트는 동작. 분석 보류.
