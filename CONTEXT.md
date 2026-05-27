# CONTEXT — 매매 전략 도메인 용어집

> 이 문서는 **용어집(glossary)**이다. 구현 세부·스펙·결정은 담지 않는다(그건 `docs/adr/`·`docs/plans/`).
> auto-stock 매매 엔진(`backend/app/worker/trading`)의 전략 관련 canonical 용어를 정의한다.

## 전략 분류 (보유기간·데이터 타임프레임 기준)

- **스캘핑 (scalping)** — 실시간 틱·호가로 구동, **5분 이하** 보유. 당일 청산. (예: `scalping_vwap`)
- **데이트레이딩 (daytrading)** — 분봉 기반(ORB·VWAP), **수십 분~수 시간** 보유, 당일 청산. (예: `daytrading`)
- **스윙 (swing)** — 일봉 기반, **수 일** 보유, 오버나잇. (예: `swing`, `swing_rsi_momentum`, `swing_ma20_pullback`)

분류 경계는 **보유기간**이 1차 기준이다. 5분 보유는 스캘핑(긴 쪽)이지 데이트레이딩이 아니다.

## 전략 구동 방식

- **틱 전략 (tick strategy)** — 실시간 틱·호가 스트림(`stream:market:tick`)으로 구동되는 전략. 공유 틱 레이어를 사용한다. 현재: `scalping_vwap`(계획), `daytrading`.
- **스케줄 전략 (scheduled strategy)** — 정해진 시각의 스캔 결과로 구동. `swing`·`closing_price`·`pullback`.

## 핵심 개념

- **스캘핑(VWAP) / `scalping_vwap`** — 오전 과매도 **평균회귀 반등** 스캘핑. *오전 + 과열아님 + 깊은 레인지바닥 **AND** 당일 VWAP 근처/이하*에서 진입해 **5분 보유** 후 청산한다. 타이트 손절 없이 넓은 재난 손절만 둔다(노이즈 강건). 기존 `scalping`·`scalping_morning`을 대체.
- **공유 틱 레이어 (shared tick layer)** — 여러 틱 전략이 공유하는 틱 처리 기반: 틱 윈도우·호가 스냅샷·청산 규칙 엔진·서킷브레이커·사전 게이트·이벤트 루프. (구현 위치/방식은 ADR 참조.)
- **사전 게이트 (pre-gate)** — 진입 신호 평가 *이전*에 종목을 거르는 스크리닝(전일 대비 상승률·체결강도·5분봉 추세·대장주 여부·유동성·저가주 차단 등). 전략 고유 진입 조건과 구분된다.
- **진입 신호 (entry signal)** vs **사전 게이트** — 사전 게이트는 "이 종목을 볼지", 진입 신호는 "지금 살지"를 판정한다.
- **레인지 하단 (range bottom / `range_position`)** — 최근 60초 틱 윈도우의 고저 구간 내 현재가 위치. 0=바닥, 1=천장.
- **VWAP 이격 (`vwap_day_gap`)** — 현재가와 당일 누적 VWAP의 차이(%). 음수=VWAP 아래(평균회귀 매수 영역).

## 비-용어 (혼동 주의)

- "스캘핑"은 더 이상 특정 전략 인스턴스 이름이 아니다(구 `scalping`·`scalping_morning`은 제거됨). **분류명**으로만 쓰고, 구체 전략은 `scalping_vwap`처럼 부른다.
