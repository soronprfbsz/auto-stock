# 핸드오프 — 스캘핑(VWAP) 신규 전략 + 틱 전략 공유 레이어 리팩터

> 작성 2026-05-27. **다음 세션이 이 문서로 이어서 구현한다.** 이번 세션은 설계·문서만(코드 변경 없음).
> 배경 근거: `docs/strategy-research.md`(VWAP 회귀 5분 백테스트), 메모리 `project_scalping_backtest_morning_pullback_2026_05_27`.
> 결정 근거: `docs/adr/0001-shared-tick-layer.md`. 용어: `CONTEXT.md`.

## 목표 (한 줄)
구 `scalping`·`scalping_morning` 두 전략을 **완전 제거**하고, 백테스트로 발굴한 **스캘핑(VWAP) = `scalping_vwap`** (오전 VWAP 회귀 5분 반등)을 유일 틱 스캘핑 전략으로 추가하며, **틱 머신을 공유 레이어로 추출**해 전략당 폴더를 분리한다.

## 확정된 설계 결정 (grill-with-docs, 2026-05-27)
| 항목 | 결정 |
|---|---|
| 코드 구조 | **공유 틱 레이어 추출**(ADR-0001). 틱 머신·사전게이트·이벤트루프 → `strategy/_shared/tick/`(경로 확정은 구현 시). `candle.py`·`indicators/` → `strategy/_shared/`. 전략 폴더는 진입+청산+얇은엔진만. `scalping/` 폴더 삭제. |
| 이름 | **스캘핑(VWAP)** / strategy_type **`scalping_vwap`** / 폴더 `strategy/scalping_vwap/` / 색상 pink(기존 scalping_morning 색 재사용 가능) |
| 분류 | 스캘핑(틱·5분 보유). realtime 그룹. |
| 진입 (C1) | **기존 사전게이트 전부 유지** + `오전(hour≤10) AND change_pct≤12 AND range_position≤0.25 AND vwap_day_gap≤0.2%`. **range와 vwap는 AND**(구 vwap_reversion의 OR 분기가 아님). 전부 config 값. |
| 청산 | timeout **300초(5분)** + 재난 SL **−2%** + **TP/be_plus/trailing 없음**. 넓은 SL이라 연속틱 체크로 충분(이산 체크 불요 — 노이즈가 −2%에 거의 안 닿음). |
| 자본 | `capital_allocation_pct` **0.05**. `daily_max_loss_rate` −10% 유지. |
| 운영 | **실거래 즉시 가동(데이터 수집 목적)**. ⚠️ 표본 3거래일·체제의존(평균회귀, 05-22 손실일)이라 손익보다 forward 데이터 수집이 1차 목적임을 인지. |

## 왜 이렇게 (요약)
- 구 `scalping`: 실거래 손실 과다. `scalping_morning`: −0.6% 타이트 손절이 틱 노이즈에 휩쓸려 net 음수(3점 백테스트가 손절 과소평가) → 둘 다 폐기.
- `scalping_vwap`: 호라이즌 5분 + 넓은 SL(−2%, 노이즈 무관) + 조기익절 제거로 추정 net +0.34%/건(gross +0.59%). 단 3일 표본이라 forward 검증 = 실거래 데이터 수집으로 진행.

## 구현 단계 (권장 순서 — 단계마다 테스트 통과 확인)

### Phase 1 — 구 스캘핑 제거 (독립·저위험; 운영 DB는 이미 둘 다 is_active=false)
- `backend/app/common/seeds.py`: `scalping_strategy`·`scalping_morning_strategy` 항목 **삭제**.
- 신규 Alembic 마이그레이션: `DELETE FROM strategy_config WHERE name IN ('scalping_strategy','scalping_morning_strategy')`. (down: 복원 불필요 — no-op 또는 주석. 과거 r0/s1 마이그레이션은 history로 보존.)
- `backend/app/worker/trading/core/engine_factory.py`: `ENGINE_REGISTRY`·`TICK_BASED_STRATEGIES`에서 `scalping`·`scalping_morning` 제거. `"default"`가 scalping 엔진을 가리키므로 신규 틱 엔진 또는 적절한 폴백으로 재지정.
- 프론트(6곳, swing_ma20 선례 역순): `entities/strategy/model/summary.ts`(STRATEGY_GROUPS realtime, getStrategySchedule 분기), `shared/lib/strategy-label.ts`(DEFAULT_LABELS/COLORS — scalping·scalping_morning 제거), `pages/strategy/StrategyPage.tsx`(strategyOrder), `pages/analysis/RealtimeFunnelCards.tsx`(STRATEGY_ORDER), `pages/analysis/AnalysisPage.tsx`(REALTIME_STRATEGIES). → scalping/scalping_morning 제거, scalping_vwap 추가는 Phase 5에서.
- 테스트: `test_reset_defaults.py`의 scalping 단언 정리. `test_tick_evaluator_morning_vwap.py`는 Phase 3/4에서 scalping_vwap 테스트로 대체.

### Phase 2 — 공유 유틸 제자리화
- `strategy/scalping/candle.py` → `strategy/_shared/candle.py`, `strategy/scalping/indicators/` → `strategy/_shared/indicators/`.
- import 경로 갱신: daytrading(`engine.py`·`vwap_pullback.py`·`orb_detector.py`), swing(`rsi_momentum_scorer.py`·`engine.py`). (grep `strategy.scalping.candle`·`strategy.scalping.indicators`)
- `pytest tests/worker/trading/ -q` 통과 확인.

### Phase 3 — 공유 틱 레이어 추출 (`strategy/_shared/tick/`)
- 이동/추출: `tick_window.py`·`orderbook.py`·`tick_exit_rules.py`·`circuit_breaker.py`·`tick_entry.py` + `engine.py`의 공통부(이벤트 루프, KIS 호가 폴링, Redis 스트림 소비, `_consumer_ids_for` 컨슈머그룹 격리, 사전게이트 스크리닝).
- **사전 게이트**(change_pct·exec_strength·5분봉 추세·대장주·유동성·저가주·VWAP drop 등)는 공유 레이어에 두고 config로 주입(현 `configure_screening` 패턴 유지). scalping_morning용 bolt-on 파라미터(`range_bottom_threshold`·`max_entry_hhmm`·`vwap_reversion_*`)와 OR 분기·`_is_after_morning`는 제거.
- 기존 scalping/daytrading 테스트(틱 윈도우·청산·서킷브레이커 등) 통과 유지.

### Phase 4 — `strategy/scalping_vwap/` 구현 (얇게)
- 진입 평가기: 공유 사전게이트 통과 + **오전(≤10시) AND change≤12 AND range_position≤0.25 AND vwap_day_gap≤0.2%**(AND). 모든 임계 config.
- 청산: 공유 청산 엔진에 `timeout 300 / sl −0.02 / tp·be·trailing off` 주입.
- 얇은 엔진: 공유 틱 레이어 + 위 진입/청산 와이어링. `engine_factory`에 `scalping_vwap` 등록(+ TICK_BASED).
- seeds.py + Alembic: `scalping_vwap_strategy` INSERT(strategy_type=scalping_vwap, display "스캘핑(VWAP)", color pink, sort_order, is_active=True, capital 0.05, 위 진입/청산 config). 
- 테스트(신규): 진입 AND 로직(range·vwap 둘 다 충족해야 진입), 오전 게이트, 사전게이트 유지, 5분 timeout 청산, −2% SL, 컨슈머그룹 격리.

### Phase 5 — 프론트 scalping_vwap 추가
- 6곳에 `scalping_vwap` 추가(라벨 "스캘핑(VWAP)", 색 pink, realtime 그룹, getStrategySchedule 분기: 진입창 09:00~10:00·"5분 보유 청산"). `st.includes("scalp")` 패턴은 자동 매칭.

### Phase 6 — 검증
- `cd backend && uv run pytest tests/worker/trading/ -q`(신규+회귀), `uv run ruff check app/`, `uv run mypy app/worker/trading/strategy/`(신규 파일 0 에러 확인 — 기존 pre-existing 다수 무시).
- `cd frontend && npx tsc -b`.
- 마이그레이션 왕복(upgrade/downgrade/upgrade), `SELECT name,is_active,config->>'capital_allocation_pct' FROM strategy_config WHERE name LIKE 'scalp%'`로 scalping_vwap만 active·0.05 확인.
- 컨테이너 백테스트 재현: `.claude/skills/strategy-tuning-analysis/scripts/scalping_vwap_reversion_backtest.py`로 C1 net +0.34% 재현 대조.

### Phase 7 — 배포·검증 (사용자 push 시 CI/CD 자동)
- push 후 운영 DB: alembic head·scalping_vwap active·구 둘 미존재 확인. 트레이딩 컨테이너 로그에 `[scalping_vwap] 엔진 시작` + 5분 청산(`tick_time_exit`) 동작 확인.
- 다음 영업일 09:00~10:00 진입 발생·10:00 이후 차단 확인.

## 리스크 / 롤백
- **체제의존·3일 표본**: 손익 기대 ≈ 변동 큼. 소액(0.05)·daily_max_loss −10%로 제한. 손실 누적 시 DB `is_active=false` + Redis `engine:reload` PUBLISH **+ 트레이딩 컨테이너 재시작**(⚠️ reload pub/sub은 기존 엔진 teardown 안 함 — 중단엔 재시작 필요. 이번 세션에서 확인됨).
- **라이브 틱 엔진 리팩터 회귀**: Phase별 테스트 통과 게이트. scalping/daytrading 기존 테스트 그린 유지가 안전판.
- 프론트 화이트리스트 누락 시 UI 미표시(메모리 `project_frontend_strategy_whitelists`).

## 참고 자산
- 백테스트 근거·후보표: `docs/strategy-research.md`(맨 끝 "오전 VWAP 회귀 5분 바운스" 섹션).
- 재현 스크립트: `.claude/skills/strategy-tuning-analysis/scripts/scalping_vwap_reversion_backtest.py`.
- 구 scalping_morning 구현 참고(제거 대상이지만 config-gated 패턴·컨슈머그룹 격리 코드 재활용): commit `cc9c773`, `tick_evaluator.py`·`engine.py`.
