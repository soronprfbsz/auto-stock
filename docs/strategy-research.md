# 신규 전략 서칭 노트

> 운영 중인 전략의 튜닝 기록은 [docs/strategy-tuning.md](strategy-tuning.md). 이 문서는 **운영에 도입되지 않은 신규 전략 후보의 발굴·백테스트·도입 보류 결정**을 누적한다.

## 목적
- 웹서치·학술 기반 신규 전략 가설을 찾아 백테스트로 사전 검증
- 도입 가치 있는 신호 발견 시 운영 도입 후보로 승격 → 운영 전환 시점부터 strategy-tuning.md로 이관
- 도입 보류된 후보도 기록해 시장 환경 변화 시 재검토 근거로 활용

## 작성 규칙
- 후보별로 ①가설·근거 ②백테스트 결과 ③caveats ④도입 결정·재검토 시점·스크립트 위치를 적는다.
- 운영 도입이 결정되면 해당 섹션은 strategy-tuning.md로 이관하고 여기엔 "이관" 한 줄 남긴다.
- 백테스트 표본 30건 미만은 참고용, 50건↑이라야 신뢰선 근접.

---

## 3~7일 스윙 후보 5변형 멀티 백테스트 (2026-05-26)

### 배경
사용자 요청: "3~7일 스윙 전략으로 높은 ROI 전략 생성". 스캘핑·데이트레이딩은 historical 호가창·분봉 부재로 백테스트 불가, 일봉 기반 스윙만 검증 가능.

웹서치 기반 검증된 후보 5종을 KOSPI 대형주 100종목·2년치 일봉으로 동시 백테스트.
- [Quantified Strategies — Swing Trading Strategies](https://www.quantifiedstrategies.com/swing-trading-strategies/) Connors RSI2 고전
- [Quantified Strategies — MACD+Bollinger 78% 승률](https://www.quantifiedstrategies.com/macd-and-bollinger-bands-strategy/)
- [Gate.io 2026 — MACD+RSI 77% 백테스트](https://www.swastika.co.in/blog/intraday-trading-using-rsi-macd-and-bollinger-bands)

### 변형 정의 (모두 max_hold 7거래일·자본 200만원·왕복비용 0.33%)
| 변형 | 진입 | 청산 |
|---|---|---|
| Connors RSI2 | RSI(2)<10 AND close>200SMA | close>5SMA OR +5%/-3% / 7일 |
| BB하단+RSI | close≤BB하단(20,2σ) AND RSI(14)<35 | close≥BB중간 OR +5%/-4% / 7일 |
| MACD 골든+추세 | MACD 신규 골든크로스 AND close>20SMA | MACD 데드 OR +4%/-3% / 7일 |
| Baseline (jabber) | 3M perf≥0% AND RSI(14)<30 | RSI≥70 OR +3%/-5% / 7일 |
| KR-Reversal | 20일 perf<0 AND RSI(14)<30 | 동일 |

### 백테스트 결과 (universe=100, 2024-05-26 ~ 2026-05-26)
| 변형 | n | 승률 | 누적 순익 | ROI/거래 | Sharpe | 평균보유 | TP_avg/SL_avg |
|---|---|---|---|---|---|---|---|
| **BB하단+RSI<35** | 451 | 51.2% | **+1.82M** | **+0.202%** | 0.052 | 3.4d | +92K / -86K |
| Baseline 3M모멘텀+RSI<30 | 51 | 62.8% | +0.07M | +0.069% | 0.020 | 2.9d | +53K / -106K |
| KR-Reversal 4주패자+RSI<30 | 347 | 57.9% | -2.08M | -0.300% | -0.085 | 2.8d | +53K / -106K |
| Connors RSI2<10+SMA200 | 898 | 42.0% | -8.69M | -0.484% | -0.151 | 1.7d | +91K / -65K |
| MACD 골든크로스+SMA20 | 997 | 40.1% | -9.50M | -0.476% | -0.153 | 2.7d | +72K / -66K |

### 도입 보류 결론 — 최근 6개월 시장 체제 변화
표면상 1위(BB+RSI +0.202%)도 **최근 6개월 적자 가속**. 누적 +1.82M의 대부분이 2024년 강세장에서 발생, 2025-12 ~ 2026-05 누적 약 **-2.5M 적자**:
- 2025-08 +944K (전성기)
- 2025-12 -509K · 2026-01 -837K · **2026-05 -1,134K**

전 5변형 공통 패턴 — 2025-12·2026-01·2026-05 큰 손실. **한국 시장 평균회귀·돌파 전략 전반이 작동 안 하는 체제 변화 진행 중**. 운영 흑자 전략(pullback real 82%·daytrading real 53%) 가동 중이라 굳이 약한 신규 신호 추가 의미 없음.

### caveats
- 슬리피지·체결 지연 미반영(시가 매수 가정, 왕복비용 0.33%만 차감)
- TP·SL 동시 충족 시 보수적 SL 우선 처리(실제는 시가 위치로 결정)
- Connors RSI2/MACD가 한국 KOSPI에서 실패한 이유 추정: 미국 S&P 500 ETF 백테스트 환경과 한국 KOSPI 대형주의 변동성·평균회귀 강도 차이

### 도입 결정 및 재검토 시점
- **도입 보류 (2026-05-26)**: 5변형 전부.
- 재검토 시점: **2026-08~11월** 사이 다시 시뮬해 BB+RSI 우위 회복 여부 관찰.
- 스크립트: `.claude/skills/strategy-tuning-analysis/scripts/shadow_multivariant_swing.py`

---

## 백테스트 가능성 메모 (스캘핑·데이트레이딩)
사용자 질문 — "스캘핑·데이트레이딩도 가능하면 그쪽으로". 결론은 사실상 불가:

| 전략 | 의사결정 시간프레임 | 필요 데이터 | 우리 인프라 | 백테스트 가능성 |
|---|---|---|---|---|
| 스캘핑 | 틱·초 (180~240초 보유) | 호가창·체결강도·imbalance | KIS API에 historical 제공 없음 | **원천적으로 불가** |
| 데이트레이딩 | 분봉 (ORB+VWAP) | 분봉 OHLCV 수개월~수년 | KIS minute_chart 당일만, `price_history` 50일치 | **데이터 부족으로 부실** |
| 3~7일 스윙 | 일봉 | 2~3년 일봉 | KIS `get_daily_price_range` 2년치 | **즉시 가능** |

데이트레이딩 백테스트는 분봉 자체 수집을 6~12개월 더 누적하면 가능. 스캘핑은 호가창 historical 부재로 외부 데이터 없이 불가.
