# counterfactual_daily.py — 일봉 반사실 백테스트 설계

> 작성 2026-06-01. 대상 전략: pullback / closing_price / breakout (오버나이트 일봉 전략).
> 목적: `strategy-tuning.md §4`에 "현재값 → 제안값 → 기대 P&L"을 정량 근거로 채우는,
> 스캘핑의 `counterfactual_scalping.py`에 대응하는 **일봉 전략용 반사실 도구**를 만든다.

## 배경·문제

`strategy-tuning-analysis` 스킬은 전략별 반사실(counterfactual) 능력이 비대칭이다:

- **scalping**: `counterfactual_scalping.py`로 "임계값을 X로 바꿨다면 P&L 얼마"를 시뮬 → §4 정량 근거 ✅
- **daytrading**: 분봉 forward(3분) < 보유(수시간) → 반사실 **데이터로 불가** (분봉 자체 수집 누적 대기)
- **pullback / closing_price / breakout**: 일봉 2년치 데이터가 있는데 반사실 도구가 **없음** ← 본 설계가 메움

closing_price+breakout family는 real 합산 **-183K** 손실 중인데 반사실 근거가 0이다. 메모리
`[오버나이트 갭이 손절 무력화]`는 "SL 튜닝 무의미·사이징만 레버"로 진단했으나, 이를 **확인·반증할
도구가 없다.** 이 스크립트가 그 도구다.

## 결정적 통찰

### 1. 진입 조건이 일봉 OHLCV만으로 100% 재구성됨
스캘핑과 달리 이 세 전략은 호가창·체결강도가 필요 없다. 스캐너가 쓰는 모든 지표가 일봉에서 계산된다:
`high_change_pct=(고가-전일종가)/전일종가`, `pullback_pct=(고가-종가)/고가`,
`change_rate=(종가-전일종가)/전일종가`, `volume_ratio=당일거래량/전일거래량`, `종가/고가`,
MA5/20/60/120, BB(20,2σ), 20일 신고가, 거래대금. → 진입 재현이 충실하다.

### 2. 오버나이트 단일바 모델
세 전략 모두 **전일 종가(15:20~15:30 동시호가) 매수 → 익일 10:00/10:30 강제청산**.
보유가 1거래일 이내이므로 **청산은 항상 다음 바(i+1) 하나에서 끝난다.** 멀티데이 루프 불필요.
`진입가 = candles[i].close`, 청산은 `candles[i+1]` 한 개로 결정.

### 3. 당일 종가 진입은 look-ahead 아님
`shadow_vpvr`는 "다음날 시가 진입"으로 look-ahead를 차단하지만, 이 전략들은 **실제로 당일 종가에
매수**한다(15:20 동시호가, 당일 고가·거래량은 이미 확정). 따라서 `진입가=당일 종가`가 라이브와
일치한다.

## 아키텍처 — 6개 유닛 (각 독립·순수함수 우선)

위치: `.claude/skills/strategy-tuning-analysis/scripts/counterfactual_daily.py`

### ① 데이터층 (shadow_vpvr 재사용)
- `load_stock_master()` → KOSPI 유니버스 (`app.domains.stock.master_loader`)
- `fetch_candles(kis, code, start, end)` → `list[DailyCandle]` (KIS `get_daily_price_range`, period="D", 2년/100바 페이지네이션)
- KIS 클라이언트 부트스트랩: `KisAuth(redis, mode) → KisRestClient → KisDomesticStock`
- `DailyCandle(date, open, high, low, close, volume)` 데이터클래스

### ② 지표층 (순수함수)
일봉 리스트와 인덱스 i를 받아 진입 판정에 필요한 지표 dict 반환:
`prev_close, high_change_pct, pullback_pct, change_rate, volume_ratio, close_vs_high,
ma5, ma20, ma60, ma120, bb_lower, bb_proximity, high_20d(직전 i-1까지), trading_value(종가×거래량),
bearish_candles(최근 5봉 중 종가<시가)`. MA/BB는 충분한 lookback이 없으면 None.

### ③ 진입규칙층 (순수함수, 전략당 1개)
실제 스캐너 임계값을 미러. 임계값은 `cfg` dict 인자로 받아 스윕 가능.

| 전략 | 진입 조건 (기본 임계값) |
|---|---|
| `entry_pullback(ind, cfg)` | `high_change_min≤hc≤high_change_max`(0.10/1.0) & `pullback_min≤pb≤pullback_max`(0.05/0.10) & 종가>MA5 & 종가>MA20 & 거래대금≥100B & 음봉≤3 |
| `entry_closing(ind, cfg)` | `vol_ratio≤volume_ratio_max`(0.5) & `hc≥high_change_min`(0.12) & 종가>MA120 & 거래대금≥500M & BB하단근접 & hc<0.25(과열제외) |
| `entry_breakout(ind, cfg)` | `min_change_rate≤cr≤max_change_rate`(0.03/0.25) & `vol_ratio≥volume_ratio_min`(1.5) & 종가/고가≥0.93 & 종가>20일신고가(직전) & 거래대금≥500M |

반환: `(entered: bool, snapshot: dict)` — snapshot은 스윕·상관 분석용 진입시점 지표.

### ④ 청산 시뮬층 (순수함수) — 갭인식 + SL우선 보수
`simulate_overnight_exit(entry_price, next_bar, exit_cfg, optimistic=False) -> (exit_price, exit_reason, pnl_pct)`

평가 순서:
1. **갭 시가 ≤ entry×(1+SL)** → 갭다운이 SL 관통 → `exit=open, reason=gap_stop` (손실=갭, SL보다 나쁨). *문서화된 -183K root cause를 정확히 포착*
2. **갭 시가 ≥ entry×(1+최종TP)** → 갭업 관통 → `exit=open, reason=gap_tp`
3. **저가 ≤ SL가** → `exit=SL, reason=stop_loss` (장중 SL이 오전에 닿았다고 보수 가정)
4. **고가 ≥ TP레벨** → 해당 분할/단일 TP 인정. (3·4 동시 충족 시 **기본=SL 우선**(보수). `optimistic=True`면 TP 우선)
5. 그 외 → `exit=open, reason=timeout` (오전 비추세 가정, 시가 프록시)

분할익절(pullback `[(0.02,0.33),(0.04,0.33),(0.05,1.0)]`)은 단일 다음바 내에서 도달 레벨까지
누적 매도로 가중평균 청산가 계산. closing_price는 분할 비활성(+5% 단일).

**근사 성격**: 산출 절대 P&L은 **보수적 하한(floor)**. 용도는 **임계값 간 상대 비교**
(cf.py 철학과 동일). `--optimistic`으로 상한도 출력해 밴드 확인 가능.

### ⑤ 스윕층
전략별로:
- **베이스라인**: 현행 config 임계값 → N·승률·평균률·순손익 합계·청산사유 분포(gap_stop/stop_loss/tp/timeout)
- **진입 임계값 단변량 스윕**: pullback `high_change_max`, closing `high_change_min`·`volume_ratio_max`, breakout `max_change_rate`·`volume_ratio_min` 등. 값별 N·승률·net pnl_sum, `★`=최소표본 충족 중 pnl_sum 최대
- **청산 스윕**: SL∈{-0.03,-0.04,-0.05,-0.06}, TP, timeout → "SL 튜닝 무의미" 가설 직접 검증
- **갭다운 노출 분포**: gap_pct 히스토그램 → 사이징 근거 (메모리: 사이징이 family의 유일 레버)

### ⑥ 출력층
cf.py/analyze 포맷 미러, stdout 평문(strategy-tuning.md §4 / research.md 붙여넣기용):
헤더(유니버스·기간·표본 커버리지·왕복비용) → 전략별 베이스라인 → 스윕표 → caveat 푸터.

## CLI
```
--universe N        (기본 200, KOSPI 마스터 상위)
--start YYYYMMDD    (기본 730일 전)
--end YYYYMMDD      (기본 오늘)
--strategy pullback|closing_price|breakout|all  (기본 all)
--cost 0.0033       (왕복비용)
--mode mock|real    (KIS auth용. P&L은 일봉가 기반이라 모드 무관)
--optimistic        (청산에서 TP 우선 → P&L 상한)
```
실행:
```bash
scp -i ~/.ssh/oracle_key .../counterfactual_daily.py ubuntu@<oracle>:/tmp/cfd.py
ssh -i ~/.ssh/oracle_key ubuntu@<oracle> \
  "docker cp /tmp/cfd.py auto-stock-api:/app/cfd.py && \
   docker exec -w /app auto-stock-api python cfd.py --universe 200"
# 끝나면 컨테이너/임시 파일 정리
```

## 테스트 (TDD)
`scripts/test_counterfactual_daily.py` — ④청산·③진입·②지표 순수함수 단위테스트
(`test_counterfactual_scalping.py` 선례). KIS/DB 호출은 통합 영역이라 단위테스트 제외.

핵심 테스트 케이스:
- ④ 갭다운 관통(시가<SL) → gap_stop, 실현=갭. / 장중 저가만 SL → stop_loss. /
  고가 TP 도달 → tp(보수: SL 동시면 stop_loss, optimistic이면 tp). / 무이벤트 → timeout=시가. /
  pullback 분할 누적 매도 가중평균.
- ③ 각 전략 경계값(예 closing hc=0.119 reject, 0.121 enter; breakout cr=0.26 reject).
- ② high_change_pct·pullback_pct·volume_ratio·BB 계산 정확성, lookback 부족 시 None.

## 검증 (정합성 점검, 딜리버러블 아님)
최근 구간 scan_detail의 실제 pullback/closing/breakout 진입과 재구현 진입을 샘플 대조해
진입 재현 드리프트를 추정한다(전 유니버스 재스캔이 실거래와 어긋나지 않는지).

## Caveats (출력 푸터에 명시)
1. 진입=완성 일봉(종가≈15:20 호가) 재구현 — orderbook 불필요 전략이라 충실하나 스캐너 장중 스냅샷 타이밍·MA 소스와 미세 차이 가능.
2. 오전 청산경로 근사: 갭은 정확, 장중은 SL우선 보수, 타임아웃=시가 프록시 → 절대 P&L 하한, 상대 비교 유효.
3. 종가 동시호가 체결 가정, 왕복비용 외 추가 슬리피지 없음.
4. 현재 KOSPI 마스터 기준 → 상장폐지 종목 제외 = 약한 생존편향.
5. 임계값을 같은 데이터로 탐색 → 과적합 위험. 가설로 취급, forward 표본으로 확인 전 운영 적용 금지.

## 범위 밖 (YAGNI)
- daytrading 반사실 (분봉 데이터 부족 — 별건, 분봉 수집 누적 후)
- 신규 전략 발굴 (그건 `shadow_*.py` → research.md 영역)
- 멀티데이 보유 시뮬 (이 전략들은 오버나이트 단일바)
- 실시간/엔진 통합 (오프라인 분석 스크립트)
