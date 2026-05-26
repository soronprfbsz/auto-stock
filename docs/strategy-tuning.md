# 전략 튜닝 노트

> **분석 일시: 2026-05-26 15:30 KST** (filled 599건, `analyze_strategy_pnl.py --indicators` + `counterfactual_scalping.py` + `shadow_swing_kr_reversal.py`)
> 신규 전략 후보 발굴·백테스트는 별도 — [docs/strategy-research.md](strategy-research.md) 참조.
> 본문(요약·게이트·지표·제안·평가)은 **위 일시의 스냅샷**이며, 매 실행 시 최신 내용으로 덮어쓴다. 시간에 따른 변화·과거 수치는 각 전략의 **변경 이력**에만 누적한다.
> **✅ enforcement 정상화(12:32 KST):** scalping 신규 게이트 6종 차단 0건이던 원인 = race condition(컨테이너 시작 직전 7초 차로 strategy_config UPDATE → publish 유실 → `_load_config`가 None 주입). reload 시그널 발사 후 `max_daily_losses_per_stock=2`·`post_sell_cooldown_sec=300` 정상 적용 확인. 시드 6종목 복원(`stocks=6 total=17`). **재발 방지: `multi_engine`에 시작 5초 후 일회성 backstop publish 추가.**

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
| swing(공시) | 0 (real1 미청산) | - | - | - | - |
| swing(RSI) | shadow N=85 | 68.2% | +0.376% | shadow +638,632 | universe 60→200·재활성(2026-05-26) |
| swing(MA20) | 0 (운영 시작 2026-05-26) | - | - | - | shadow N=769 41.7%·+0.097%·최근 6M +4.44M. 실거래 표본 누적 대기 |

## 게이트 조치 큐 (지금 무엇을 할지)

> 분류: ①헛수고-제거 / ②유의미-유지·강화 / ③도입 / ④수정·미작동. 각 전략 §4의 요약.

| 전략 | 게이트/레버 | 분류 | 조치 | 상태 |
|---|---|---|---|---|
| 공통 | **multi_engine 시작 backstop publish** | ④수정 | 시작 race(strategy_config UPDATE→publish 유실)로 모든 신규 키 `None` 주입 → reload 시 정상 적용. 첫 사이클 5초 후 일회성 publish 추가 | 적용됨 — 다음 컨테이너 재시작 시 검증 |
| scalping | `max_daily_entries_per_stock` 캡 | ④수정 | DB 시드 enforcement(878fe7a). 12:32 reload 후 종목별 진입수 시드 정상(`stocks=6 total=17`) | 검증 대기(다음 거래일) |
| scalping | `max_pullback_attempts_per_wave`(second_pullback) | ①헛수고 | cf.py +0.17%/건·52%승(n=63) → 완화 | 적용됨(5→10) — enforcement 점검 후 효과 검증 |
| scalping | `below_vwap_day`(`vwap_drop_block_pct`) | ①헛수고 | cf.py +0.14%/건·50%승(n=484) → 완화 | 적용됨(0.008→0.015) |
| scalping | `trend_gate_warmup_min` (시초가 30분 4게이트 skip) | ③도입 | day/5min_downtrend·strength_low·below_vwap_day 시초가 헛발동 | 적용됨(0→30) — 효과 검증 표본 부족 |
| scalping | `loss_streak`/`reentry` 분류·영속화 | ④수정 | tick_time_exit·no_momentum이 record_loss 누락 → classify_exit_reason | 적용됨(28f8181) — 검증 대기 |
| scalping | `post_sell_cooldown_sec` | ③도입 | sell 후 N초 같은 종목 진입 금지 | 적용됨(0→300) — 12:32 reload 후 주입 정상 |
| scalping | `max_daily_losses_per_stock` | ③도입 | 일일 손실 누적 ≥N이면 진입 금지 (profit 리셋 없음) | 적용됨(0→2) — 12:32 reload 후 주입 정상 |
| scalping | `falling_knife` | ①헛수고(약) | cf.py +0.08%·43%(n=152) | 보류·관찰 |
| scalping | `low_price`·`volume_low` | ②유지 | 슬리피지 상쇄 | 완료(유지) |
| scalping | `IMBALANCE_RATIO_THRESHOLD` | ②유지 | cf.py 1.3 상향 미개선 | 관찰 |
| scalping | `exec_strength` 하한 | ③도입? | cf.py ≥~140서 +(46%, n=13) | 관찰(표본 작음) |
| swing(RSI) | universe 확대 + 재활성 | ④수정·④도입 | scan_universe_limit 60→200 + 비중 0.0→0.1. shadow 시뮬 ROI +0.376%/거래, 승률 68%(N=85) | 적용됨(2026-05-26) — 운영 6개월 후 재평가 |
| swing(RSI) | 한국 적합 변형(4주패자) | ①헛수고 | shadow N=675서 ROI +0.015% (사실상 0). 도입 안 함 | 폐기(2026-05-26) |
| pullback | `high_change_max` 0.20→0.18 | ②유의미 | 고 tercile 33%(저82/중75, n=28) | 제안(신뢰선 근접) |
| daytrading | `volume_ratio` 상한 | ②유의미 | 고 tercile 33%(저50/중70, n=31) → 고volume_ratio 차단 | 제안(신뢰선 근접) |
| daytrading | 14시 진입 | ③도입 | 14시 17%·-12,481(13시는 +개선) | 제안 |
| daytrading | quality 게이트 | ④미작동 | candidate 대비 차단≈0 | 제안 |
| daytrading | `not_enough_up_candles` | ①헛수고? | [GE] +0.20(n=44) | 데이터대기 |
| closing_price | `high_change_min` 0.12 | ②유의미 | 단조성 약함 | 보류 |

---

## scalping — enforcement 정상화, 다음 거래일 효과 검증

### 1. 전략 요약
200건(mock 71 / real 129), 73승 127패 **36%**, -0.25%/건, **-157,481**. real 129건 47승82패 36%·**-127,007**. 손실은 `tick_stop_loss` **65건 -280,575**(건당 -4,317)에 압도적 집중, `tick_time_exit` 69건 25% -53,960, `tick_no_momentum` 10건 -15,480. 수익은 `tick_take_profit` 15건 +88,137·`tick_be_plus_exit` 38건 +93,553·`tick_trailing_stop` 3건 +10,844.

### 2. 진입 게이트 평가
candidate 34,098 대비 entry_rejected 74,730이 주 필터. signal 294 → entry 201. `signal_shadow` **897건**(loosen 모집단 빠르게 축적).

**✅ enforcement 정상화 — race condition fix.** 10:26 컨테이너 시작 직후 7초 차로 strategy_config UPDATE가 발생했고, routers의 reload publish가 trading-engine pubsub listener 미가동 상태에서 유실. 결과적으로 `_load_config`가 `max_daily_losses_per_stock=None`·`post_sell_cooldown_sec=None`을 메모리에 주입 → 캡·쿨다운 게이트가 `None` 가드에서 우회됐다. 컨테이너 코드와 DB 값은 모두 정상이었음.

12:32 KST 수동 reload 발사 후 로그:
- `종목 연속 손절·일일 손실 cap·post_sell_cooldown 적용  max_daily_losses_per_stock=2 post_sell_cooldown_sec=300` (None→정상)
- `당일 진입 횟수 복원  stocks=6 total=17`
- `연속손절·재진입·일일손실·매도시각 상태 복원  last_entry_stocks=6 streak_stocks=6 daily_loss_stocks=6 last_sell_stocks=6`

**재발 방지**: `multi_engine`에 첫 사이클 시작 5초 후 일회성 backstop publish 추가(`MultiStrategyEngine._startup_reload_backstop`). 시작 race로 reload signal이 유실돼도 listener 등록 직후 한 번 더 publish해 새 config 강제 재로드.

**[GE] 게이트 효용성** (전체 기간): 정당 — not_market_leader(-0.39)·no_range_bottom(-0.15)·strength_low(-0.11)·day_downtrend(-0.08)·5min_downtrend(-0.04)·blacklisted(-0.08)·change_low(-0.05). 과차단 — second_pullback(+0.21)·below_vwap_day(+0.14)·falling_knife(+0.11)·low_price(+0.09)·volume_low(+0.01).

### 3. 지표 ↔ 손익 상관 (N=200)
- **재진입 분석([R]) — 핵심·악화 지속**: 1회 -13,672 / 2-3회 15round 33% -20,078 / **4-6회 44round 41% -50,298** / 7회+ 133round 36% -73,433. **다진입(4회+) 21종목 누적 -123,731**(이전 -119,889 → 추가 악화). **최대 재진입 18회**(↑). 캡 미작동을 강하게 시사.
- candidate 스캔 지표(volume_change_rate·change_rate) 방향성 없음.
- **카운터팩추얼(`cf.py`) — 라벨 209건/1,392 (15.0% 커버리지)**. 베이스라인(imbalance≥1.3 AND range≤0.4): 표본 점진 증가 중. imbalance 상향은 여전히 미개선.
- **시간대([5])**: 9시 39%·-60,150, 10시 45%·-24,213, 11시 31%·-30,465, 12~14시 전부 0%·-42,653.

### 4. 튜닝 조정점 제안
1. **enforcement 정상화 완료 (12:32 KST)** + **시작 backstop publish 추가**(이번 PR) — 다음 컨테이너 재시작 시 None 주입 재발 없음. 다음 거래일에 6개 신규 메커니즘(`max_daily_losses_per_stock`·`post_sell_cooldown_sec`·`max_daily_entries_per_stock`·`loss_streak`·classifier·`trend_gate_warmup_min`) 효과 일괄 측정.
2. **검증 포인트(다음 거래일)**: ①entry_rejected에 `max_daily_losses%`·`post_sell_cooldown%`·`stock_loss_streak%`·`reentry_cooldown%` block_reason 차단 건수 출현, ②다진입 4회+ 종목 누적 손실(현재 -123K)이 신규 진입에서 0~소액으로 수렴, ③점심 일시정지 통과 후 13:30+ 손익이 가지치기됐는지([5] 시간대).
3. **호가 임계값 — 현행 유지(②)**: cf.py상 imbalance 1.3 상향 미개선.
4. (관찰) exec_strength 하한 강화 — `cf.py`서 ≥~140 양(+) 신호, 표본 더 필요.

### 5. 전략 자체 평가
누적 -157K로 **최대 손실, 가속 중**. 그러나 enforcement 미작동이 원인이었음이 확인됐고 정상화·재발방지까지 완료. 다음 거래일에 6개 메커니즘 효과를 일괄 측정하면 전략 자체의 유지·축소 판단이 가능. 그 전엔 비중 보수적 유지.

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
- 2026-05-26 enforcement 미작동(6게이트 차단 0건) 원인 확인 = 시작 race로 config가 `None`/`None`으로 주입(10:26 시작 vs 10:26:15 DB UPDATE, publish 유실). 12:32 KST 수동 reload로 정상화 — `max_daily_losses_per_stock=2`·`post_sell_cooldown_sec=300` 적용 확인.
- **2026-05-26 `multi_engine`에 시작 backstop publish 추가** — 첫 사이클 시작 5초 후 일회성 `engine:reload` publish로 race 재발 방지(`MultiStrategyEngine._startup_reload_backstop`).
- 승률 추이: 2026-05-18 ~49% → 05-21 39% → 05-22 36% → 05-26 36% (정체·악화 지속, enforcement 정상화 후 다음 거래일 재측정).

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

## swing(공시) — 거래 이력 거의 없음

real 매수 1건(주요사항보고서 트리거) 미청산. 종결 표본 0. quality_block 24/candidate 26으로 게이트는 동작. 분석 보류.

---

## swing(RSI) — shadow 시뮬로 폐기 결정 번복, universe 확대 후 재가동

### 진단 경위
운영 데이터 후보 0건(2026-04-29~05-22, 4,800건 모두 quality_block). 92.9%가 `rsi_not_oversold`(RSI≥32). 학술 연구는 한국 시장에서 전통 모멘텀 효과 음(-)·부재를 보고([ScienceDirect](https://www.sciencedirect.com/science/article/abs/pii/S0275531921000258), [ResearchGate](https://www.researchgate.net/publication/388410691_Momentum_and_reversal_effects_in_the_Korean_stock_market)) → 초기엔 폐기·한국 적합 변형(단기 reversal) shadow 시뮬 권장.

### Shadow 시뮬 결과 (universe=200 KOSPI 대형주, 2024-05-26 ~ 2026-05-26, 자본 200만원/거래)
| 변형 | n | 승률 | TP 평균 | SL 평균 | 누적 순익 | ROI/거래 |
|---|---|---|---|---|---|---|
| **기존 가설**(3M모멘텀+RSI<30) | 85 | **68.2%** | +52,644 | -105,603 | **+638,632원** | **+0.376%** |
| 한국 적합(4주패자+RSI<30) | 675 | 65.0% | +52,473 | -106,104 | +207,502 | +0.015% |

**의외의 발견**: 학술 권고와 정반대 — 기존 가설이 ROI 25배 좋음. TP/SL 평균은 동일(+52K/-106K)이나 시그널 품질이 다름. kr_reversal은 표본 8배 많지만 노이즈 다수, 3M 모멘텀 필터가 진짜 reversal candidate 선별. 종목 분포: kr 174/200(분산) vs baseline 60/200(강한 모멘텀주 집중).

### 운영 0건의 진짜 원인
`scan_universe_limit=60`이 너무 좁음. KIS 마스터 코드순 KOSPI 60종목으로는 RSI<32까지 도달하는 종목이 거의 없음. 시뮬에서 baseline이 60종목에 분포한 사실 = 200으로 확대해야 후보 출현.

### 적용된 변경 (2026-05-26)
- `scan_universe_limit` 60 → **200** (KOSPI 대형주 풀 확대)
- `capital_allocation_pct` 0.0 → **0.1** (재활성, swing(공시) 0.2→0.1 환원)
- `rsi_threshold=32` 유지, `min_3m_performance=0` 유지 (기존 가설 그대로)

### 한계·caveats
- 슬리피지·체결 지연 미반영 (시가 매수 가정, 왕복비용 0.33%만 차감)
- 2024-08 한 달이 누적의 큰 부분(+2.6M) → 시장 환경 의존성 높음
- 백테스트 표본 85건은 신뢰선 근접(연 ~320K). 운영 6개월 데이터로 재검증 필요
- 일중 TP·SL 동시 충족 시 보수적 SL 우선 처리 (실제는 시가 위치로 결정)

### 5. 전략 자체 평가
shadow 결과로 폐기 결정 번복. **universe 확대 후 재가동, 운영 6개월 후 후보 출현·승률 재평가**. ROI/거래 +0.376% 백테스트 수치를 못 따라가면 다시 비활성.

### 변경 이력
- 2026-05-26 후보 0건 분석 → 일시 비활성(비중 0.1→0.0).
- 2026-05-26 한국 적합 변형(4주패자+RSI<30) shadow 시뮬(N=675) → ROI 거의 0으로 폐기.
- 2026-05-26 baseline shadow(N=85) ROI +0.376% 발견 → 재활성(비중 0.0→0.1) + `scan_universe_limit` 60→200. 운영 검증 대기.
- 스크립트: `.claude/skills/strategy-tuning-analysis/scripts/shadow_swing_kr_reversal.py`

> 신규 전략 후보 발굴·백테스트 기록은 [docs/strategy-research.md](strategy-research.md) 참조.
