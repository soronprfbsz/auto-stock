# 백테스트 모듈

신규 전략 검증용 백테스트 엔진. 운영 엔진과 분리된 오프라인 시뮬레이션.

## Earnings Surprise 전략

**가설**: 실적 서프라이즈 공시 후 2~6주간 주가가 방향성 있게 움직이는 경향(PEAD)이 한국 시장에도 존재한다.

**프록시 스코어 (Phase 1, AI 없음)**:
- 공시 제목 → event_type (earnings/contract/buyback/approval/other)
- 본문 → QuantHints 추출 (YoY, 흑자전환, 계약 규모, 자사주 규모)
- 기본 점수 + 정량 보너스 = 0~100

**진입/청산**:
- 진입: 공시 다음 거래일 시초가 매수 (점수 ≥ 70)
- 익절 +15% / 손절 -8% / 트레일링 (고점 -7%) / 최대 보유 20거래일

## 사용법

### 의존성 설치

```bash
cd backend
uv sync
```

### 1단계: 데이터 수집 (~30분~1시간)

```bash
cd backend
python -m app.worker.backtest.cli collect --start 2024-01-01 --end 2025-12-31
```

출력:
- `data/disclosures_2024-01-01_2025-12-31.csv` (공시 메타)
- `data/disclosures_with_body_2024-01-01_2025-12-31.csv` (본문 포함)
- `data/prices_2024-01-01_2025-12-31.csv` (종목별 일봉)

### 2단계: 시뮬레이션 + 리포트

```bash
# 기본 (점수 70, 보유 20일)
python -m app.worker.backtest.cli run --start 2024-01-01 --end 2025-12-31

# 보유기간 4개 동시 비교
python -m app.worker.backtest.cli run --start 2024-01-01 --end 2025-12-31 \
    --min-score 70 --compare-holdings

# 임계값 탐색
python -m app.worker.backtest.cli run --start 2024-01-01 --end 2025-12-31 \
    --min-score 80 --target-pct 0.20 --stop-pct -0.10
```

출력:
- 콘솔: 전체 성과 + 버킷별 분석
- `data/report_*/trades.csv`: 개별 거래 내역
- `data/report_*/by_score_bucket.csv`: 점수대별
- `data/report_*/by_event_type.csv`: 이벤트 타입별
- `data/report_*/by_year.csv`: 연도별
- `data/report_*/by_exit_reason.csv`: 청산 사유별

## 다음 단계 (Phase 2)

Phase 1 결과에서 엣지 확인 시 AI 스코어링 추가:

```bash
# (미구현) AI 스코어링 기반 백테스트
python -m app.worker.backtest.cli run-ai --start 2024-01-01 --end 2025-12-31
```

- Gemini/Claude로 SwingScoreResult 계산
- 프록시 대비 추가 엣지 검증
- 비용: ~$5~15 (데이터량 따라)
