# 스크리닝 탈락 사유 추적 개선

> 다음 세션에서 이 파일을 참고하여 작업 진행.

## 문제

분석 화면에서 스크리닝 결과를 드릴다운하면 "상세 기록이 없습니다"로 표시되는 전략이 있음.
scan_log에는 "17건 수집, 긍정 공시 없음" 같은 요약만 있고, 개별 종목이 **왜** 탈락했는지 scan_detail에 기록되지 않아 분석 불가능.

## 영향 범위 — 전략별 현황 확인 필요

| 전략 | scan_detail 기록 여부 | 확인 파일 |
|---|---|---|
| **swing (공시)** | ❌ 미기록 | `backend/app/worker/trading/strategy/swing/disclosure_scan_service.py` |
| **swing_rsi_momentum** | ❌ 확인 필요 | `backend/app/worker/trading/strategy/swing/rsi_scan_service.py` |
| **closing_price** | ✅ 일부 기록 | `backend/app/worker/trading/strategy/closing_price/engine.py` |
| **breakout** | ✅ 일부 기록 | `backend/app/worker/trading/strategy/closing_price/breakout_scanner.py` |
| **pullback** | ✅ 일부 기록 | `backend/app/worker/trading/strategy/pullback/engine.py` |
| **daytrading** | ❌ 확인 필요 | `backend/app/worker/trading/strategy/daytrading/engine.py` |
| **scalping** | ✅ 기록됨 | `backend/app/worker/trading/strategy/scalping/engine.py` (이번 세션에서 추가) |
| **scalping_momentum** | ✅ 기록됨 | `backend/app/worker/trading/strategy/scalping_momentum/engine.py` |

## 작업 내용

### 1. 각 전략의 스캐너/스크리너에서 탈락 종목을 scan_detail에 기록

**공통 패턴** (scalping에서 이미 구현된 방식 참고):
```python
from app.common.logging.scan_detail_logger import record_scan_detail

# 탈락 시:
await record_scan_detail(
    db,
    scan_log_id=scan_log.id,
    stock_code=stock_code,
    stock_name=stock_name,
    phase="entry_rejected",      # 또는 "screening_rejected"
    block_reason="부정적 공시(감자)",  # 구체적 탈락 사유
    price_at_event=current_price,
    strategy_type=strategy_type,
    trading_mode=trading_mode,
    pipeline_id=pipe_id,         # 종목별 파이프라인 그룹핑용
)
```

### 2. 전략별 구체적 수정 포인트

#### swing (공시) — `disclosure_scan_service.py`
- `_analyze_disclosures()` 또는 `_score_disclosure()` 에서 각 공시의 판정 결과(긍정/부정/중립)를 scan_detail에 기록
- 탈락 사유 예시: "부정적 공시(유상증자)", "중립 공시(정기보고)", "공시 유형 미해당", "점수 미달(15/100)"

#### swing_rsi_momentum — `rsi_scan_service.py`
- RSI/모멘텀 스코어링에서 탈락 종목의 사유 기록
- 탈락 사유 예시: "RSI 과매수(75>70)", "모멘텀 점수 미달(30/100)", "거래량 부족"

#### daytrading — `engine.py`
- ORB/VWAP 진입 판단에서 탈락 사유 기록
- 탈락 사유 예시: "ORB 미돌파", "VWAP 하회", "횡보장 감지"

### 3. DB 부담 최소화 전략

- **탈락 종목도 전부 기록하되**, 동일 scan_log 내 동일 사유는 1건만 (중복 방지)
- scan_detail 테이블에 이미 인덱스가 있으므로 조회 성능 문제 없음
- 필요 시 30일 이상 된 scan_detail 자동 정리 배치 추가

### 4. 프론트엔드 — 이미 지원됨

`ScanDetailContent.tsx`와 `PipelineTimeline.tsx`는 scan_detail 레코드가 있으면 자동으로 표시.
백엔드에서 기록만 추가하면 UI 수정 불필요.

## 검증 방법

1. 각 전략 스캔 실행 후 분석 > 스크리닝에서 드릴다운
2. 탈락 종목별 사유가 표시되는지 확인
3. "상세 기록이 없습니다" 메시지가 사라지는지 확인

## 참고

- scalping의 파이프라인 추적 구현: `engine.py`의 `_process_tick` 내 `evaluate_with_reason()` + `record_scan_detail()` 패턴
- scalping_momentum의 진입 거부 반복 방지: `_entry_reject_cache` 패턴 (5분봉 단위 쿨다운)
