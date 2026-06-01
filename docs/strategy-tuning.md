# 전략 튜닝 노트

> **분석 일시: 2026-05-29 12:27 KST** (filled 684건, `analyze_strategy_pnl.py --indicators` + `counterfactual_scalping.py`)
> 신규 전략 후보 발굴·백테스트는 별도 — [docs/strategy-research.md](strategy-research.md) 참조.
> 본문(요약·게이트·지표·제안·평가)은 **위 일시의 스냅샷**이며, 매 실행 시 최신 내용으로 덮어쓴다. 시간에 따른 변화·과거 수치는 각 전략의 **변경 이력**에만 누적한다.
> **상태 요약:**
> - **scalping_vwap day-2 누적**: **12 종결(real-only) 33%·-0.41%·-12,114**, alloc=0.1. [GE] `strength_low` n=123(50↑ 신뢰선 도달): 막힌 틱 +0.375% 57% 상승 — **명확한 과차단**, 완화 검토 1순위.
> - **마이그레이션 3키 누락 여전 미해결**: `max_daily_losses_per_stock`·`post_sell_cooldown_sec`·`trend_gate_warmup_min`. day-2 누적에서도 즉시 재진입 패턴 재발(2-3회 7round 14%·-14,570) — **복원 권장 유지**.
> - **pullback real 급락**: 75% +35K → **69% -42K**. 신규 손실 1건 -77,315 추가(11시 진입). 통합도 +63K → -14K로 반전 — real 75% 환상이 깨짐.
> - **daytrading 신규 발견(2026-06-01 갱신)**: "오전 고점→오후 반납" give-back이 **구조적**(real 23라운드트립 중 peak≥+1.5% 도달 8건 중 5건이 대부분 반납, 9거래일 중 7일 분산). vwap_exit 18건 6%승 -37,767·14시 매도 9건 11%승 -32,789로 3중 교차검증. **신규 도구 `counterfactual_daytrading.py`로 정량화** → **14:00 익절 마감(time_profit_lock)** 제안(real cf +3.94%p, 보수·검증대기). 트레일링 발동선 낮추기는 승자 클리핑으로 **역효과**(cf Δ-3.87%p). 게이트 제거는 **반증**(게이트 정당, 레버는 청산타이밍).
> - **closing_price family real**: -169K → **-183K** (closing 신규 1건 -14,478, breakout 변동 없음). 손실 비대칭 구조 그대로.
> - **scalping(레거시) 동결**: 214 종결 -193K 변동 없음. strategy_type='scalping' 신규 매수 0건 확인 — 활동 종료 명확.

전략별 실거래 성과와 유의미 지표를 기록하는 살아있는 문서.
진입 게이트·파라미터를 **어떻게 튜닝할지 판단**하는 근거로 쓴다. `strategy-tuning-analysis` 스킬로 갱신한다.

## 작성 규칙
- 전략마다 5항목: ①전략 요약 ②진입 게이트 평가 ③지표↔손익 상관(재진입 포함) ④**튜닝 조정점 제안**(config 키/코드 상수 + 현재값→제안값 + 기대 효과, **확신 전까지 비움**) ⑤전략 자체 평가.
- **본문은 최신 분석 스냅샷으로 덮어쓴다** — 과거 비교는 변경 이력으로.
- 표본 30건 미만 = 참고용, 50건↑ = 신뢰. **real 전용 — mock은 유령체결로 부정확, 튜닝에 사용 안 함**(모든 도구 real 기본).
- P&L = FIFO + 수수료·세금 차감. 게이트/파라미터 변경 시 **변경 이력**에 한 줄.

## 전략별 요약

| 전략 | 종결 표본 | 승률 | 평균률 | 순손익 | real 별도 |
|---|---|---|---|---|---|
| pullback | 30 (mock17/real13) | 60% | +0.71% | **-13,892** | **real 69% (-41,986)** |
| daytrading | 50 (mock22/real28) | 40% | +0.38% | -39,916 | **real 39% (-46,241)** — 06-01 갱신 |
| breakout | 18 (mock7/real11) | 67% | +2.31% | **+17,624** | real 64% (**-94,708**) |
| closing_price | 27 (mock9/real18) | 41% | -0.64% | -91,869 | real 39% (**-88,719**) |
| scalping(레거시) | 214 (mock71/real143) | 34% | -0.28% | **-193,232** | **real 33% (-162,758)** — 05-28부터 zero activity |
| **scalping_vwap** | **12 (real12)** | **33%** | **-0.41%** | **-12,114** | real-only, day-2 누적 |
| swing(공시) | 1 (real1) | 0% | -3.27% | -4,170 | "무반응 정리" 3거래일 |
| swing(RSI) | 0 종결 (운영 재활성 05-26) | - | - | shadow N=85 68%·+0.376% | universe=200·alloc=0.1 활성. 후보 출현 대기 |
| swing(MA20) | 0 종결 (운영 시작 05-26) | - | - | shadow N=769 41.7%·+0.097% | universe=100·alloc=0.1 활성. 실거래 표본 대기 |

> **closing_price 엔진 family(closing_price+breakout) real 합산**: **-183,427**(직전 -169K → -183K, closing 신규 1건 -14K 추가, breakout 변동 없음). 둘 다 `high_change_min=0.12` 공유. 손실 구조는 큰 손절(−5%대) 편중, 익절은 분할 소액 — **family 차원 점검 미해결, 손실 악화 지속**.

## 게이트 조치 큐 (지금 무엇을 할지)

> 분류: ①헛수고-제거 / ②유의미-유지·강화 / ③도입 / ④수정·미작동. 각 전략 §4의 요약.

| 전략 | 게이트/레버 | 분류 | 조치 | 상태 |
|---|---|---|---|---|
| scalping_vwap | **`strength_low` 게이트** | ①헛수고/과차단 | [GE] 막힌 틱 +0.375% 57% 상승 n=123 — **50건↑ 신뢰선 도달, 단정 가능**. config 키: `tick_screening.execution_strength_min`(현재 추정 105~110). 완화 또는 임계값 하향 검토 | **제안(완화)** — 1순위 |
| scalping_vwap | **`max_daily_losses_per_stock` 키 누락** | ④수정/③도입 | 마이그레이션 직전엔 =2로 영속됐던 키가 신규 config엔 없음. 같은 종목 2손절 시 정지 안 됨. day-2 누적 [R] 2-3회 진입 7round 14%·-14,570 — 정확히 이 게이트가 필요한 패턴 재발 | **누락 확인** — 복원 제안 |
| scalping_vwap | **`post_sell_cooldown_sec` 키 누락** | ④수정/③도입 | =300 키가 신규 config에 없음. 매도 후 즉시 재매수 가능 — day-1 034220 09:29 손절 후 09:31 재매수 패턴 누적 중 | **누락 확인** — 복원 제안 |
| scalping_vwap | **`trend_gate_warmup_min` 키 누락** | ④수정/③도입 | =30 키 누락. 시초가 30분(09:00-09:30) 추세 4게이트 skip 동작 안 함. day-2 09시 진입 손익 -12,548(10건/30%) | **누락 확인** — 복원 제안 |
| 공통 | **scalping_strategy → scalping_vwap_strategy 마이그레이션** | ④수정(검증) | 2026-05-28 09:12 KST DB row 단일화. 컨테이너 재기동 후 cap 유효(scalping_vwap 종목당 최대 2회 매수 확인). **결정 필요**: 3개 dropped 키 복원 여부(위 항목) | 적용됨 — drop 키 복원 결정 보류 |
| scalping_vwap | `5min_downtrend` [GE] | ①과차단? | [GE] +0.166(n=45). 표본 50건 미만, 신뢰선 미달 | 데이터대기 |
| scalping_vwap | `blacklisted` [GE] | 관찰 | [GE] +0.054(n=348). 표본 충분하나 +값 작음 | 유지·관찰 |
| scalping(레거시) | `IMBALANCE_RATIO_THRESHOLD` cf.py | ②유지 | cf.py 라벨 388건/2,087(18.6%), 베이스라인 33건 36% -0.0598. 단변량 ★: range_width_pct≥1.673 n=39 43.6% +0.0357 (유일한 양전환), 그 외 전부 음수. scalping_vwap에서 재추적 권장 | 관찰(scalping_vwap signal_shadow 축적) |
| scalping(레거시) | `vwap_drop_block_pct`(=0.008) | ②유지 | 0.015→0.008 강화 적용. 효과는 표본 누적 후 측정 | 적용됨 — 검증대기 |
| scalping(레거시) | `max_pullback_attempts_per_wave` (5) | ②유지 | 10→5로 회귀. 효과는 표본 누적 후 측정 | 적용됨(5) — 검증대기 |
| daytrading | **14:00 익절 마감 (`time_profit_lock`)** | ③도입 | **신규 핵심 제안**. cf `time 14:00 p>0` = Δ+3.94%p(real 23건), 14시 매도 9건 11%승 -32,789·give-back 구조적. 14시 이전 진입 수익 포지션을 14:00에 청산(진입 blackout과 대칭). 승자 무손상 | **제안(보수·검증대기)** |
| daytrading | **14시 진입 차단(blackout)** | ②유지 | 라이브 `trading_windows.entry_blackout_windows`=[14:00→15:00] **이미 활성**(05-26 적용). 14시 진입 손실 차단 작동 중 | 적용됨 |
| daytrading | **트레일링 발동선 낮추기** | ②유지(변경금지) | cf `trail 1.5/1.0` Δ**-3.87%p**(디아이씨 3.61→0.70 등 큰 승자 클리핑), 1.0/0.75와 비단조 = 불안정. 현행 act 2.5%/drop 1.5% 유지 | 변경 금지 |
| daytrading | `not_enough_up_candles` | ②유지(완화 철회) | 직전 "완화 제안" **철회**. 이미 2→1 floor(라이브 확인), [GE]+0.229는 forward일 뿐 vwap_exit(6%승)로 실현 안 됨, 오늘 pre5m 모멘텀 강화(3d1dc84)와 충돌 | 유지 |
| daytrading | `volume_ratio`·`change_rate` 상한 | ②관찰 | [6] 고 tercile 31%(저43/중57, n=41). 비단조·표본<50 — 관찰 유지 | 관찰 |
| daytrading | 게이트 제거(진입 확대) | — 반증 | [GE] below_vwap -0.152 등 주 게이트는 손실 차단 정당. risk_block 완화 시 30%승률에 저품질만 증가 | 제거 부적절 |
| pullback | `high_change_max` 0.20→0.18 | ②유의미 | config=0.18 확인. 고 tercile(≥0.185) 33%(저75/중67, n=30) | 적용됨(05-26) — 효과 검증대기 |
| pullback | **11시 진입 점검** | ③도입? | 11시 진입 2건 0%·-79,749, 9시 28건 64% +65,857 대비 명확. 표본 작으나 일관 적자 | 관찰 (표본 누적) |
| closing_price | `high_change_min` 0.12 | ②유의미 | 단조성 약함(저40/중33/고50, n=27) + family real -183K 악화 | 보류 — family 차원 점검 |
| breakout | `change_rate` 상한 | ②관찰 | 고 tercile 25%(저88/중67, n=18). pullback과 동일 패턴(고가변동률 클수록 나쁨) | 관찰(표본 축적) |
| breakout | `min_trading_value` 강화 | ②? | trading_value 저43/중86/고75(n=18) 비단조이나 패평균 254B vs 승평균 603B | 관찰(표본 축적) |
| swing(공시) | `무반응 정리` 청산 정책 | ②관찰 | 단일 1건이 3거래일 -2.9% 무반응 정리로 종결. 청산 룰 자체는 작동 — 진입 게이트의 후행 평가 | 데이터대기(N=1) |
| swing(RSI) | universe 200·재활성 | ④수정·④도입 | scan_universe_limit=200·alloc=0.1 확인. 후보 출현 0 지속(quality_block 5,700) | 적용됨(05-26) — 6개월 후 재평가 |
| swing(MA20) | 운영 시작 | ② | 운영 활성, candidate 3·quality_block 213·entry_rejected 1. 표본 0 | 데이터대기 |

---

## scalping 마이그레이션 (legacy → scalping_vwap, 2026-05-28 09:12 KST)

### 무엇이 바뀌었나
이전엔 `scalping_strategy` 라는 단일 config row가 `tick_screening`에 6개의 조건형 키를 가지고 있었다(`max_daily_entries_per_stock`·`max_daily_losses_per_stock`·`post_sell_cooldown_sec`·`loss_streak_hard_limit`·`loss_streak_cooldown_min`·`trend_gate_warmup_min`). 오늘 09:12 KST에 `scalping_vwap_strategy`만 남도록 통폐합되면서, 신규 config의 `tick_screening`엔 24개 키가 있으나 **`max_daily_losses_per_stock`·`post_sell_cooldown_sec`·`trend_gate_warmup_min` 3개가 없다**. 캡(`max_daily_entries_per_stock=3`)과 loss_streak(`_hard_limit=4`·`_cooldown_min=15`)은 유지됐다.

### 결정해야 할 것
- 누락된 3개 키를 **복원할 것인가, 폐기할 것인가**. 누락은 의도(`scalping_vwap`이 충분히 다른 청산 룰을 쓰므로 시간차 게이트가 불필요)일 수도 있고, 단순 마이그레이션 누락일 수도 있다. **scalping_vwap day-2 누적도 정확히 이 게이트가 필요한 패턴이 재발**([R] 2-3회 진입 7round 14% -14,570). → **복원 권장 유지**.
- `vwap_drop_block_pct` 0.015→0.008(강화), `max_pullback_attempts_per_wave` 10→5(회귀)도 함께 변경됨. 이 두 변경의 효과는 표본이 쌓이면 재측정.

### 영향
- 레거시 `scalping_strategy`로 기록된 214 종결은 더 이상 신규 표본을 추가하지 않는다(05-28부터 zero activity 확인).
- 신규 `scalping_vwap`이 day-2 누적 12 종결로는 의미 있는 결론 도출 어려우나, `strength_low` 게이트는 신뢰선 도달.
- **레거시 분석은 닫고, scalping_vwap을 새로운 표본으로 본다.**

---

## scalping(레거시) — 활동 종료, 누적 손실 -193K로 동결

### 1. 전략 요약
214건(mock 71 / real 143), 73승 141패 **34%**, -0.28%/건, **-193,232**. real 143건 47승96패 33%·**-162,758**. 직전 스냅샷(05-27 09:47) 대비 real +5건 추가(전부 손실, 승 47 고정). 손실은 `tick_stop_loss` **72건 -311,393**(건당 -4,325)에 집중, `tick_time_exit` 75건 23% -58,826, `tick_no_momentum` 10건 -15,480. 수익은 `tick_take_profit` 16건 94% +88,070·`tick_be_plus_exit` 38건 +93,553·`tick_trailing_stop` 3건 +10,844. **2026-05-28 활동 없음** — `scalping_vwap`으로 이관.

### 2. 진입 게이트 평가 (분석 기간 누적)
candidate 36,706 대비 entry_rejected 79,630이 주 필터. signal 326 → entry 215. `signal_shadow` **1,546건**.

**[GE] 게이트 효용성** (전체 기간): 정당 — not_market_leader(-0.349)·no_range_bottom(-0.153)·signal_cooldown(-0.126)·strength_low(-0.103)·blacklisted(-0.075)·no_confirm_signal(-0.071)·day_downtrend(-0.069)·5min_downtrend(-0.032)·change_low(-0.019)·volume_low(-0.009)·low_tick_rate(-0.009). 과차단 신호 — second_pullback(+0.210, n=59)·low_price(+0.182, n=83)·below_vwap_day(+0.140, n=497)·falling_knife(+0.110, n=153). lunch_pause +0.006(n=2001, ≈0).

**캡 검증**: 05-27 종목 018880에서 4건 위반(09:11·09:35·09:54·10:04, 전부 real filled, 4개 distinct entry로 fragmentation 아님). reload 이전 위반(05-22 036540 7건 등 다수)에 더해 마이그레이션 직전 1건. **마이그레이션 이후 strategy_type='scalping' 신규 활동 없음** — 잔여 회귀이며 추가 조치 없음.

### 3. 지표 ↔ 손익 상관 (N=214)
- **재진입 분석([R])**: 1회 9round 22% -14,462 / 2-3회 17round 29% -17,120 / **4-6회 44round 34% -53,922** / **7회+ 144round 35% -107,728**. **다진입(4회+) 22종목 누적 -161,650**. 최대 재진입 18회. 순번별 기대값 1~7번+ 전부 음수(-116~-1,420avg) → 재진입 자체가 손실원이었음을 확정 — `scalping_vwap`에서도 캡=3 유지가 정답.
- **카운터팩추얼(`cf.py`) — 라벨 388건/2,087(18.6%), real only**. 베이스라인(imbalance≥1.3 AND range≤0.4): n=33, 36.4%, pnl_sum **-0.0598**. 단변량 스윕 ★: `imbalance_ratio≥2.847` -0.069, `range_position≥0.545` -0.051, **`range_width_pct≥1.673` n=39 43.6% +0.0357 (단변량 유일한 양전환)**, `exec_strength≥140` -0.057, `change_pct≥17.65` -0.158, `recent_60s≥0.192` -0.101. 페어와이즈에서 `1.3-2.0×≤0.2` n=5 80% +0.030 (n 작음). **range_width_pct가 처음으로 양전환** — 표본 39라 신뢰선 미만, scalping_vwap에서 재추적 권장.
- candidate 스캔 지표(change_rate 저26/중44/고32·volume_change_rate 저30/중34/고38) 약한 비단조 — 신뢰 안 됨.
- **시간대([5])**: 9시 81건 35% -79,909, 10시 81건 43% -28,060, 11시 31% -30,465, **12~14시 전부 0%·-54,798**(14시 9건 -31,693 최악). lunch_pause는 정당하나 점심 해제 직후 14시 청산 전패 — scalping_vwap에서도 14시 진입 차단 후보.

### 4. 튜닝 조정점 제안
1. **scalping_vwap에 누락된 3 키 복원 제안(③/④)**: `max_daily_losses_per_stock=2`·`post_sell_cooldown_sec=300`·`trend_gate_warmup_min=30`. 레거시에서 도입됐던 게 마이그레이션에서 빠졌다. **day-1 데이터가 정확히 이 게이트가 필요한 패턴**(034220 2연패·09:29 손절 후 09:31 재매수). 단, 의도적 제거였을 가능성도 배제 못함 — 코드 또는 설계 메모 확인 필요.
2. **range_width_pct 후속 추적(③/관찰)**: cf.py 단변량 유일한 양전환(≥1.673 n=39 +0.0357). 표본 39라 단정 어려우나, 신규 진입 게이트 후보로 scalping_vwap signal_shadow에 데이터 추적.
3. **레거시 cap 위반은 닫음**: strategy_type='scalping' 신규 활동 없음. scalping_vwap에서 캡=3 정상 동작 중(최대 2/종목/일).

### 5. 전략 자체 평가
누적 -193K로 운영 종료. 표본은 신규 추가되지 않으며 `scalping_vwap`이 후속. **분석 시 향후 scalping 가족 손익 = scalping(레거시) + scalping_vwap 합산**으로 본다.

**변경 이력**
- 2026-05-15 14일 분석으로 헛수고 게이트 7개 완화(가장 무용: `max_pullback_attempts_per_wave`).
- 2026-05-18 `max_daily_entries_per_stock=3` config 설정.
- 점심 진입정지(11:15~13:30) 게이트 추가(007c9fa).
- 2026-05-21 사이징 progressive·호가/구간 피처 저장 시작(2c67678).
- 2026-05-22 `signal_shadow` + cf.py 배포(8689ac0); `[GE]` 섹션 추가(1a152d1); below_ma5 stale 라벨 수정.
- 2026-05-22 cf.py 정밀검증: `max_pullback_attempts_per_wave` 5→10; `vwap_drop_block_pct` 0.008→0.015; 시초가 09:00-09:30 추세 4게이트 skip 도입(fe2af45, `trend_gate_warmup_min` 0→30).
- 2026-05-22 재진입 캡 미작동(인메모리 리셋) → DB 시드 enforcement 수정 배포(878fe7a).
- 2026-05-22 `classify_exit_reason`(28f8181); `post_sell_cooldown_sec`(0→300) + `max_daily_losses_per_stock`(0→2) 도입(24c5b6d).
- 2026-05-26 enforcement 미작동(6게이트 차단 0건) 원인 = 시작 race로 config `None` 주입 → 12:32 KST 수동 reload + `multi_engine` 시작 backstop publish 추가.
- 2026-05-27 `tick_screening` 6키 전부 DB 영속 재확인, cf.py 256→330건, 단변량/페어와이즈 양전환 없음.
- 2026-05-27 종목 018880 4건 매수(09:11/09:35/09:54/10:04, 캡=3 회귀). 마이그레이션 직전 잔여 케이스.
- **2026-05-28 09:12 KST 마이그레이션**: `scalping_strategy` row 삭제, `scalping_vwap_strategy`로 단일화. `max_daily_losses_per_stock`·`post_sell_cooldown_sec`·`trend_gate_warmup_min` 3개 키 dropped(복원 결정 보류). `vwap_drop_block_pct` 0.015→0.008(강화), `max_pullback_attempts_per_wave` 10→5(회귀).
- **2026-05-28 strategy_type='scalping' 신규 활동 없음** — 레거시 운영 종료.
- 2026-05-29 strategy_type='scalping' 신규 매수 0건 재확인 (2026-05-28 이후 zero). 누적 214 종결·-193K 동결.
- 승률 추이: 2026-05-18 ~49% → 05-21 39% → 05-22 36% → 05-26 36% → 05-27 35% → 05-28 34%(real 33%, 정체·완만 악화 끝).

---

## scalping_vwap — day-2 누적, `strength_low` 과차단 신뢰선 도달

### 1. 전략 요약
12건(real only, mock 0), 4승8패 **33%**, -0.41%/건, **-12,114**. 직전 day-1(8건 38%·-7,333) 대비 신규 4건 1승3패 -4,781. 청산 누적: `tick_take_profit` 1건 +5,053, `tick_time_exit` 5건 60% +2,709(2건 추가, +969 기여), `tick_stop_loss` 3건 -10,332(1건 추가, -2,728), `tick_no_momentum` 3건 -9,544(1건 추가, -3,022). trade_reason: `호가+구간하단+VWAP회귀` 7 / `구간하단+VWAP회귀` 5.

시간대([5]): 9시 10건/30%/-12,548, 10시 1건/100%/+5,053, 11시 1건/0%/-4,619 — **9시 진입 손실 누적 큼**.

### 2. 진입 게이트 평가
candidate 435 · `signal_shadow` 237 · signal 35 · entry 12. entry_rejected **4,829**.

**[GE] 게이트 효용성** (scalping_vwap 한정, 누적):
- **`strength_low` n=123, +0.375%, 57% 상승, 17% SL 도달**: **50건↑ 신뢰선 도달**. 막힌 틱이 평균 +0.375% 회복하고 절반 넘게 상승 — **명확한 과차단**.
- **`5min_downtrend` n=45, +0.166%, 56% 상승, 16% SL 도달**: 표본 50 미달이나 + 방향성 일관.
- **`blacklisted` n=348, +0.054%, 46% 상승**: 표본 충분하나 + 값 작음(슬리피지 영역).
- **정당(유지)**: `low_price` n=54 -0.067% / `after_morning` n=573 -0.061% / `low_tick_rate` n=136 -0.044%.

`after_morning`(시초가 30분 차단)이 정당(−)으로 작동 중 — `trend_gate_warmup_min` 키 누락에도 별개 게이트가 동작 중인 것으로 보임.

### 3. 지표 ↔ 손익 상관 (N=12, 표본 부족)
- **재진입([R])**: 진입1회 5round 60% +2,456 / **2-3회 7round 14% -14,570**. 순번별: 1번 8건/50%/+19avg, 2번 3건/0%/-3,182avg, 3번 1건/0%/-2,728avg. **순번 단조 하락 — 캡=3 유지 정당성 재확인**.
- **`max_daily_losses_per_stock` 필요 패턴 재발**: 2-3회 진입 라운드 14% 승률·-14,570 손실 누적. 같은 종목 2손절 시 정지 게이트가 있었다면 회피 가능했던 영역.
- cf.py는 레거시 scalping과 통합 라벨(388건), scalping_vwap signal_shadow 237건은 cf.py 단독 분석 가능 수준이나 본 분석에서 별도 출력 안 함 — 다음 분석에서 분리 옵션 검토.
- 청산 시점: 5분 시간만료 청산이 빈번(`tick_time_exit` 5건 60% 승률) — VWAP회귀 5분 청산 룰 정상 동작.

### 4. 튜닝 조정점 제안
1. **`strength_low` 게이트 완화(①, 1순위)**: [GE] n=123 신뢰선 도달, +0.375% 명확. 코드 상수 또는 config 키(`tick_screening.execution_strength_min` 추정) 확인 후 임계값 하향. 회피 추정: 막힌 123건 평균 +0.375% × 일부가 진입 가능 신호 → 새 진입 +α 확보. 단, 슬리피지(저가주) 영역 아니므로 실효성 있을 전망.
2. **누락 3 키 복원(④/③, 최우선)**: 위 마이그레이션 섹션 참조. day-2 누적도 정확히 이 게이트가 필요한 [R] 2-3회 -14,570 패턴 재발. **결정 필요**: 마이그레이션 의도였는지 단순 누락이었는지 확인 후 복원/폐기.
3. **`5min_downtrend`·`blacklisted` 관찰(①관찰)**: + 방향성 있으나 표본 N=45는 신뢰선 미달, `blacklisted`는 +0.054 미세. 추가 표본 확보 후 재평가.
4. **순번별 단조 하락 확인(②)**: 캡=3 유지 정당. 다음 분석에서 신뢰선(50건+) 도달 후 재확정.
5. 9시 진입 손실(10건/30%/-12,548) 관찰 — `trend_gate_warmup_min=30` 복원 시 9시 손실 줄어들 가능성. 표본 누적 후 측정.

### 5. 전략 자체 평가
day-2 누적 12 종결, 33%·-12,114. 50건 신뢰선 미달이나 핵심 게이트 1개(`strength_low`)가 신뢰선 도달해 행동 가능. **다음 세션 1순위 = `strength_low` 임계값 코드 위치 확인 및 완화 적용**. 마이그레이션 3키 복원도 병행. 비중(alloc=0.1) 유지, 50건 종결 표본까지 관찰.

**변경 이력**
- 2026-05-27 scalping_vwap 도입(VWAP회귀 5분, SL -2%, net+0.34% 백테스트, 로컬 main 756e5bb 미push).
- 2026-05-28 09:12 KST scalping_vwap_strategy config row 단일화(마이그레이션). cap=3 유지, 3개 시간차 키 누락.
- 2026-05-28 첫 8 종결: 38%·-7,333. 034220·242040 즉시 재진입 손실 패턴 발생.
- 2026-05-29 day-2 누적 12 종결: 33%·-12,114(신규 4건 1승3패). [GE] `strength_low` n=96→123으로 신뢰선 도달, +0.481→+0.375 여전 강한 + 방향성 유지. `low_price` n=43→54로 정당(−) 영역 전환. 마이그레이션 3키 누락 상태 변동 없음.

---

## pullback (눌림목반등) — real 급락, 11시 진입 점검 강화

### 1. 전략 요약
30건(mock 17 / real 13), 18승 12패 **60%**, +0.71%/건, **-13,892**. real 13건 9승4패(**69%**, **-41,986**). 직전(real 75% +35K) 대비 신규 손실 1건이 -77,315 추가되며 real 합계가 처음으로 음수로 전환. mock 17건 53% +28,094는 변동 없음.

수익은 `분할익절 +5%` 9건 +309,749 / `분할익절 +2%` 5건 +66,803 / `분할익절 +4%` 4건 +40,692에 집중, 손실은 `손절 -4.5~9.9%` 다수 + `시간만료 11:00` 2건 -79,749.

### 2. 진입 게이트 평가
candidate 47 대비 quality_block 1,039로 강하게 거른다(정상). entry_rejected 10. **order_failed 59건** — 직전 분석에서도 동일 수치 — 진입 기회 손실 누적 중.

### 3. 지표 ↔ 손익 상관 (N=30)
- **고가변동률(`high_change_pct`)**: 저 75% / 중 67% / 고 33% (경계 0.154/0.185) → **클수록 나쁨**, 고 tercile에서 급락. `high_change_max=0.18`(적용됨, 0.185 경계 근접) 타당성 재확인.
- **거래대금(`trading_value`)**: 저 62% / 중 75% / 고 44% (경계 234B/567B) → 중 최우, 초고유동성(고) 불리.
- **재진입([R])**: 진입1회 12round 17%·-269,123 vs **4-6회 8round 100%·+168,927**. 순번 단조 상승(1번 -9,486avg → 4번 +46,650avg) → **캡 금지** 재확인. 직전과 동일.
- **시간대([5])**: 9시 28건 64% +65,857 / **11시 2건 0% -79,749** — 11시 진입은 100% 패배 일관.

### 4. 튜닝 조정점 제안
- **`scanner.high_change_max` 0.18 유지(②, 적용됨)**: 고 tercile(≥0.185) 33% vs 저·중 67~75%. 효과 측정 위해 표본 추가 필요.
- **11시 진입 점검 강화(③/관찰)**: 11시 2건 0%·-79,749로 100% 패. 표본 작으나 일관 적자 — 11시 한정 진입 보수화(예: 익절 폭 축소·SL 강화)나 시간 차단 검토. pullback은 통상 09시 매수가 정상 패턴.
- **order_failed 59건 정체**: 진입 시도는 늘었으나 실거래 종결 정체 (직전과 동일 59건). 주문 실패 원인 별도 점검 여지.
- (캡 금지) `max_daily_entries_per_stock`는 pullback에 적용하지 말 것 — 다진입(4회+) 100%·+168K는 명확한 수익원.

### 5. 전략 자체 평가
real 69%·-42K로 **75% 환상 깨짐**. 단일 -77K 손실 1건이 누적의 큰 부분 — 표본 13건이라 한 건 변동성이 큼. 분할익절 구조는 견고하나 큰 손절(-4.5~9.9%) 발생 시 익절 30건+가 1건에 상쇄됨. **11시 진입 점검 + 손절폭 검토**가 다음 우선순위. 비중·진입 룰은 유지(과민 조정 금지).

**변경 이력**
- 2026-05-13 진입 임계값 강화(`high_change_max=0.20` 등, 2496c4e).
- 2026-05-26 16:40 `scanner.high_change_max` 0.20→0.18 적용.
- 2026-05-27 신규 `손절 -6.0%` 1건(-39,077)으로 real 82%→75%·+74K→+35K. order_failed 32→41.
- 2026-05-28 신규 종결 0건, order_failed 41→59.
- 2026-05-29 신규 real 1건이 -77,315 추가, real 75% +35K → **69% -42K** 전환. 통합 +63K → -14K. order_failed 59 유지.

---

## daytrading — 오전 고점→오후 반납(give-back) 구조적, 14:00 익절 마감 제안 (2026-06-01)

> real-only(mock 제외). 표본: aspnl FIFO real 28종결 / give-back 분석은 per-stock-day real 23라운드트립.

### 1. 전략 요약
real 28종결 39% **-46,241**(mock은 무시). 손실은 **give-back 청산**에 몰린다 — `vwap_exit` 18건 6%승 **-37,767**, `stop_loss` 7건 0%승 **-53,948**, `market_close`(15:00 강제) 8건 50% -6,019. 즉 **오전~정오 고점을 만든 포지션이 오후에 VWAP 아래로 되밀려 vwap_exit/손절로 닫히는 구조**. 익절(`partial_tp`+`full_tp`)이 일부 상쇄하나 손실 청산이 압도.

### 2. 진입 게이트 평가 — 대부분 정당, 제거 부적절
[G] candidate 3,501 → 실제 entry 21. risk_block 77,427·entry_rejected 31,703이 깔때기. **[GE] 막힌 틱 forward로 보면 주 게이트가 모두 손실 차단(정당)**: below_vwap(1037, **-0.152%**), below_or_high(1756, -0.032), pullback_vol_high(1920, -0.032), no_swing_formed(579, -0.031), vwap_already_triggered(612, -0.040). **과차단 후보는 약함**: `not_enough_up_candles`(109, +0.229)는 이미 floor(min_recent_up_candles=1)이고 forward+가 vwap_exit(6%승) 통과 못 함 + 오늘 모멘텀 강화(3d1dc84)와 충돌 → **완화 철회**. `volume_low`(431, +0.018)는 execution-cost(슬리피지 상쇄) → 유지. **결론: daytrading은 게이트 제거가 수익 레버 아님 — 레버는 청산 타이밍.**

### 3. 손익 패턴 (give-back · 시간대 · 재진입)
- **give-back(핵심)**: real 23라운드트립 중 장중 고점 ≥+1.5% 도달 8건 중 **5건이 대부분 반납** — TIGER휴머노이드 +2.26→**-0.28**, 광전자 +1.54→**-0.56**, KODEX코스닥150 +1.70→+0.33, SOL AI반도체 +1.55→+0.45, 대원전선 +1.60→+0.93. 고점 시각이 **11:29에 4회** 군집(늦은 오전 고점→오후 페이드). 9거래일 중 7일 분산 = **구조적, 당일 국면 탓 아님**.
- **시간대([5], 매도시각)**: 12시 +13,453 → 13시 -910 → **14시 9건 11%승 -32,789(최악)** → 15시 -6,019. 오후로 끌수록 악화.
- **재진입([R])**: 진입1회 19round 16% -47,842 vs **4-6회 15round 67% +9,928**. 순번 단조 **상승** → daytrading은 재진입이 이득 = **캡 금지** 유지.

### 4. 튜닝 조정점 제안 (`counterfactual_daytrading.py` real 23건 근거)
1. **【핵심】14:00 익절 마감 `time_profit_lock` 신규 도입** (③, 제안·보수·검증대기): cf `time 14:00 p>0` = **Δ+3.94%p**(BASE -1.75→+2.19), 14시 이전 진입 수익 포지션을 14:00에 청산. 디아이씨(4.52)·SOL(3.00)·반도체(2.55) **승자 전원 보존**하면서 give-back 패배자만 구제(0190C0 -2.26→+0.32, TIGER휴머노이드 -0.28→+1.19). **라이브 entry blackout(14:00)과 대칭** — "매수도 매도도 14시". 위치: `exit/schema.py`에 `time_profit_lock{is_enabled,after,min_pnl_pct}` 필드 + `parser.py` 배선 + `DayTradingExitManager.check_exit`에 full_tp 다음·trailing 앞 분기. config 키: `exit_rules.time_profit_lock`(없음→`{is_enabled:true,after:'14:00',min_pnl_pct:0.0}`). 가역(플래그 1줄), 50건 후 재평가.
2. **트레일링 발동선 낮추기 금지** (②유지): cf `trail 1.5/1.0` = **Δ-3.87%p**(디아이씨 3.61→0.70 등 큰 승자 클리핑), 1.0/0.75(+1.56)와 비단조 = 불안정·과적합. 현행 `trailing_stop` act 2.5%/drop 1.5% **유지**.
3. **게이트 제거 부적절** (반증): §2 — 주 게이트는 손실 차단 정당, risk_block 완화 시 30%승률에 저품질만 증가. `not_enough_up_candles` 완화 철회.
4. `volume_ratio`·`change_rate` 상한: [6] 고 tercile 31%(저43/중57, n=41) 비단조·표본<50 — 관찰 유지.

### 5. 전략 자체 평가
real 39%·-46K. 진짜 누수는 **진입 품질(승률 39%) + 청산 타이밍(give-back)** 둘. 진입은 오늘 pre5m 모멘텀·VWAP 봉종가 게이트(3d1dc84)로 손봤고, 청산은 **14:00 익절 마감**이 가장 견고한 다음 레버(가역·승자 무손상). 비중 유지, time_profit_lock 도입 후 forward 50건 재평가. **mock은 더 이상 튜닝에 사용 안 함**(유령체결 부정확).

**변경 이력**
- 2026-05-15 거래량비율 시간정규화(RVOL-TOD, 718efe5).
- 2026-05-26 14시 진입 차단 blackout 적용(라이브 `entry_blackout_windows`=[14:00→15:00] 활성 확인).
- 2026-06-01 트레일링 익절 도입(6a4e4aa, act 2.5%/drop 1.5%) + 진입 품질 게이트 강화(3d1dc84, pre5m 모멘텀 +0.001·VWAP 봉종가).
- 2026-06-01 **give-back 분석 + `counterfactual_daytrading.py` 신규 도구**. real 23건 cf: 현행 트레일링 거의 무발동(고점이 발동선 2.5% 못 넘김), **14:00 익절 마감 +3.94%p가 최선**(승자 무손상). 트레일링 발동선 낮추기는 역효과(Δ-3.87%p). 게이트 제거 가설 반증. 직전 "not_enough_up_candles 완화" 제안 철회.

---

## closing_price (Dante Core) — real -89K 악화 지속

### 1. 전략 요약
27건(mock 9 / real 18), 11승 16패 **41%**, -0.64%/건, -91,869. real 18건 7승11패(**39%**, **-88,719**). 직전(real 17건 41% -74K) 대비 신규 1건 0승1패 -14,478 추가. 손실은 큰 손절(-5%대) 다수에 집중, 익절은 +5~9%대 분할.

### 2. 진입 게이트 평가
candidate 58 대비 quality_block 1,035로 강하게 거른다(정상). entry_rejected 116, capital_block 115.

### 3. 지표 ↔ 손익 상관 (N=27)
- **고가변동률(`high_change_pct`)**: 저 40% / 중 33% / 고 50% (경계 0.126/0.174) → 비단조, 단조성 없음.
- **거래대금(`trading_value`)**: 저 40% / 중 44% / 고 38% (경계 58.6B/105.8B) → 방향성 없음.

### 4. 튜닝 조정점 제안
- (보류) `high_change_min 0.12` — 단조성 없어 단독 강화 근거 부족.
- **family 차원 점검(③/관찰, 우선순위 격상)**: closing_price+breakout(엔진 별칭)이 real 합산 **-183,427**(직전 -169K → -183K, closing 신규 1건이 -14K 기여). 손익 비대칭(큰 손절 vs 소액 분할익절)은 여전 — **청산룰**(엔진 공유)을 의심하되 진입 게이트 먼저 점검 원칙 유지. 비중 하향 검토 가치 격상.

### 5. 전략 자체 평가
real 39%·-89K로 **악화 지속**. alloc 0.2 비중 대비 손실 비대칭이 누적 심화. 비중 하향 또는 손절폭/익절 룰 재검토가 다음 우선순위. 표본 축적 + family 분석 병행.

**변경 이력**
- 2026-05-18 `high_change_min` 0.07→0.12(f247d8b).
- 2026-05-27 real 16건 -18,367 → 17건 -74,241(신규 손절 1건).
- 2026-05-28 신규 종결 0건. family(breakout 포함) real 합산 -189K → -169K(breakout 기여).
- 2026-05-29 신규 real 1건 -14,478(`시간만료 9:30 pnl=-2.1%`). real 41% -74K → **39% -89K**. family real -169K → **-183K (악화 지속)**.

---

## breakout (종가돌파) — 신규 4건 3승1패로 real -115K → -95K 개선

### 1. 전략 요약
18건(mock 7 / real 11), 12승 6패 **67%**, +2.31%/건, **+17,624**. real 11건 7승4패(**64%**, **-94,708**). 직전(14건 64% -2,645, real 7건 57% -114,977) 대비 **+4건 종결, 3승1패**로 real 누적 -114,977 → -94,708 (+20,269 개선). mock 7건 5승2패 71% +112,332(분할익절 +8% 1건 +142K 기여). 손익 비대칭(큰 손절 vs 소액 분할익절)은 여전 — 손절 6건 평균 -45K vs 분할익절 8건 평균 +30K. **64% 승률에도 real -95K**는 익절 분할 크기 < 손절 크기 구조.

### 2. 진입 게이트 평가
candidate 36 대비 quality_block 998로 강하게 거른다(정상). entry_rejected 17, capital_block 98, already_holding 3,646.

### 3. 지표 ↔ 손익 상관 (N=18, 참고용)
- **trading_value**: 승 603B vs 패 254B (격차 137%), tercile 저 43% / 중 86% / 고 75% (경계 162B/875B) → 비단조이나 패평균 대비 양호. 표본 작음.
- **volume_ratio**: 승 4.19 vs 패 2.64, tercile 저 71% / 중 33% / 고 100% → 비단조, 중 노이즈.
- **change_rate**: 승 0.105 vs 패 0.151, tercile 저 88% / 중 67% / 고 25% (경계 0.094/0.151) → **클수록 나쁨**, 단조 하락.

### 4. 튜닝 조정점 제안
- (②, 관찰) **change_rate 상한 강화** — 고 tercile(≥0.151) 25% vs 저 88%. pullback과 동일 패턴(고가변동률 클수록 나쁨). 표본 N=18 신뢰선 미만이나 방향성 일관. `closing_price_strategy`의 `high_change_max` 점검 가치.
- **손익 비대칭 점검(family)**: 큰 손절 vs 소액 분할익절 구조 → closing_price 공유 엔진 차원에서 손절폭/익절 룰 재검토(closing_price §4 참조).

### 5. 전략 자체 평가
real 64%·-95K. 신규 4건 3승1패로 개선됐으나 손절 크기가 익절을 압도. `closing_price` 엔진 별칭이라 family로 묶어 판단. 비중(alloc 0.3) 대비 손실 큼 — 보수적 유지·family 분석.

**변경 이력**
- (closing_price 엔진과 공유) 2026-05-18 `high_change_min` 0.07→0.12.
- 2026-05-27 real 4건 25% -161K → 7건 57% -114,977(익절 3건 추가).
- 2026-05-28 real 7→11건, 4→7승, 64%, -94,708 (+20K 개선). change_rate 단조 음(-) 재확인(n=18).
- 2026-05-29 신규 종결 0건. real 11건 64%·-94,708 유지. closing_price family 합산은 closing 신규 -14K로 -183K로 악화.

---

## swing(공시) — 첫 종결 -3.27%, "무반응 정리" 정책 검증

### 1. 전략 요약
1건(real 1), 0승 1패 **0%**, -3.27%, -4,170. 종목 024880, 2026-05-21 09:45 매수 @5,550(주요사항보고서 자기주식취득결정), **2026-05-27 14:00 매도 @5,380**(`무반응 정리 (3거래일, -2.9%)`). 3거래일(5/21·5/22·5/26) 보유 후 반응 없어 시간 청산 룰로 종결.

### 2. 진입 게이트 평가
candidate 30 대비 quality_block 44, ai_block 18·ai_pass 12, capital_block 8, entry 1. 게이트는 강하게 거른다 — 1건/30 candidate 진입율 3.3%.

### 3. 지표 ↔ 손익 상관 (N=1)
표본 1건 — 분석 불가.

### 4. 튜닝 조정점 제안
- **"무반응 정리" 청산 정책 작동 확인(②관찰)**: 단일 케이스이나 3거래일 -2.9% 룰이 의도대로 작동. 향후 1~2건 누적되면 표본화.

### 5. 전략 자체 평가
표본 N=1로 판정 보류 정당. 진입 게이트는 강하게 거르고 있고 청산 정책은 작동. **공시 트리거 후보 출현 자체가 희소** — 표본 축적까지 6~12개월 지속 관찰.

**변경 이력**
- 2026-05-21 09:45 첫 real 매수(024880, 주요사항보고서).
- 2026-05-27 14:00 첫 real 매도(024880, 3거래일 -2.9% 무반응 정리, -4,170).

---

## swing(RSI) — universe 확대 후 재가동, 후보 출현 0 지속

### 운영 상태 (2026-05-29 확인)
`swing_rsi_momentum_strategy` is_active=true, `scan_universe_limit=200`·`capital_allocation_pct=0.1` 적용 확인. 종결 0건. quality_block 5,700건으로 후보 entry 도달 못 함 — RSI<32 후보 출현 여부가 1차 관문.

### Shadow 시뮬 결과 (universe=200 KOSPI 대형주, 2024-05-26 ~ 2026-05-26, 자본 200만원/거래)
| 변형 | n | 승률 | TP 평균 | SL 평균 | 누적 순익 | ROI/거래 |
|---|---|---|---|---|---|---|
| **기존 가설**(3M모멘텀+RSI<30) | 85 | **68.2%** | +52,644 | -105,603 | **+638,632원** | **+0.376%** |
| 한국 적합(4주패자+RSI<30) | 675 | 65.0% | +52,473 | -106,104 | +207,502 | +0.015% |

### 한계·caveats
- 슬리피지·체결 지연 미반영(시가 매수 가정, 왕복비용 0.33%만 차감).
- 2024-08 한 달이 누적의 큰 부분(+2.6M) → 시장 환경 의존성 높음.
- 백테스트 표본 85건은 신뢰선 근접(연 ~320K). 운영 6개월 데이터로 재검증 필요.

### 5. 전략 자체 평가
shadow 결과로 폐기 결정 번복. **universe 확대 후 재가동, 운영에서 후보가 실제로 출현하는지가 1차 관문**. 출현 후 6개월 승률 재평가. ROI/거래 +0.376% 백테스트 수치를 못 따라가면 다시 비활성.

### 변경 이력
- 2026-05-26 후보 0건 분석 → 일시 비활성 → baseline shadow(N=85) ROI +0.376% 발견 → 재활성(비중 0.0→0.1) + `scan_universe_limit` 60→200. 한국 적합 변형(N=675)은 ROI≈0으로 폐기.
- 2026-05-27 운영 config 확인. 종결 여전 0건.
- 2026-05-28 quality_block 5,100→5,400. 여전 entry 도달 0.
- 2026-05-29 quality_block 5,400→5,700. 여전 entry 도달 0.
- 스크립트: `.claude/skills/strategy-tuning-analysis/scripts/shadow_swing_kr_reversal.py`

---

## swing(MA20 눌림목) — 운영 시작, 실거래 표본 대기

`swing_ma20_pullback_strategy` is_active=true, `scan_universe_limit=100`·`capital_allocation_pct=0.1` 확인. 운영 시작(2026-05-26) 이후 candidate 3·quality_block 213·entry_rejected 1·**entry 1** — **첫 entry 도달**. 매수 trade_reason 분포: `manual_backfill=1, MA20눌림목=1`. 종결 0건(보유 중). shadow 백테스트 N=769 41.7%·+0.097%/거래·최근 6개월 +4.44M(체제 변화에서도 흑자)로 도입. 실거래 표본 누적 후 평가 — 신규 전략 발굴 경위는 [docs/strategy-research.md](strategy-research.md) 참조.

**변경 이력**
- 2026-05-26 운영 시작. is_active=true, universe=100, alloc=0.1.
- 2026-05-28 첫 candidate 1건 관측, quality_block 통과해 entry_rejected 1건 — 진입 직전 게이트에서 차단. 종결 0건 지속.
- 2026-05-29 candidate 3·quality_block 213·entry 1(첫 실거래 매수, 종목 000590 CS홀딩스 보유 중). 종결 0건(보유 중).

> 신규 전략 후보 발굴·백테스트 기록은 [docs/strategy-research.md](strategy-research.md) 참조.
