# 종목 상세 차트 기간 검색 — 설계 문서

- 날짜: 2026-05-19
- 상태: 승인됨

## 배경 / 문제

종목 상세 화면(`StockDetailPage`)의 가격 차트는 1일/1주/1달/1년 고정 탭만 제공한다.
모두 "현재 기준 최근 N" 추세만 보여줘, 특정 과거 날짜(예: 어제)의 분봉 차트나
사용자가 지정한 기간의 일봉 차트를 볼 수 없다.

## 목표

1. 1일 탭에서 특정 과거 거래일의 분봉 차트를 조회한다.
2. 새 "기간" 탭에서 시작일~종료일 범위의 일봉 차트를 조회한다.
3. 기존 1주/1달/1년 탭과 1일 실시간 동작은 그대로 유지한다 (하위호환).

## 비목표

- 과거 여러 날에 걸친 분봉 연속 조회.
- 차트 종류 변경(캔들 등). 현행 라인 차트를 유지한다.

## 현행 구조

- FE: `widgets/price-chart/PriceLineChart.tsx` — period state(`1d`/`1w`/`1m`/`1y`),
  `stockApi.getChart(code, period)` 호출. `1d`만 WebSocket 실시간 갱신.
- BE: `GET /stocks/{code}/chart?period=` → `StockService.get_chart_data` → KIS.
  - `1d`: `get_today_full_minutes` (당일 분봉, 30건씩 배치 호출). KIS 실패 시 DB 폴백.
  - `1w`/`1m`: `get_daily_price(period="D")`, `1y`: `period="W"`. `_PERIOD_DAYS` cutoff로 필터.
- KIS 클라이언트: `external/kis/domestic_stock.py`. `get_minute_chart`는 당일 데이터만 제공.

## 설계

### 백엔드

**KIS 클라이언트 (`external/kis/domestic_stock.py`)**

- `get_minutes_by_date(stock_code, date) -> list[MinutePrice]`
  - KIS 주식일별분봉조회로 특정 과거일의 분봉 조회.
  - TR id·path·output 필드는 구현 착수 시 KIS 공식 `open-trading-api` GitHub 예제로 확정
    (후보: `inquire-time-dailychartprice` / `FHKST03010230`).
  - 한 호출에 ~30건만 반환 → `get_today_full_minutes`와 동일하게 기준 시각을 거슬러
    배치 반복으로 09:00~15:30 전체 수집.
  - 신규 경로를 `API_PATHS`에 추가.
- `get_daily_price_range(stock_code, start, end, period="D") -> list[DailyPrice]`
  - `inquire-daily-itemchartprice` + `FID_INPUT_DATE_1`/`FID_INPUT_DATE_2`.
  - 호출당 100건 한계 → 종료일 기준 역방향 페이지네이션, 최대 2년.

**엔드포인트 (`domains/stock/routers.py`, `services.py`)**

- `GET /stocks/{code}/chart`에 선택적 쿼리 파라미터 추가:
  - `date` (YYYY-MM-DD): 1일 분봉의 대상 날짜.
  - `from`, `to` (YYYY-MM-DD): 기간 일봉 범위.
- `get_chart_data` 분기:
  - `from`+`to` 존재 → `get_daily_price_range`.
  - `period=1d` & `date` 존재 & `date` < 오늘 → `get_minutes_by_date`.
  - `period=1d` & (`date` 없음 또는 오늘) → 기존 `get_today_full_minutes`.
  - 그 외 → 기존 동작.
- 파라미터가 없으면 기존 동작과 완전히 동일 (하위호환).
- 응답 스키마 `ChartPointResponse`는 변경 없음.

### 프론트엔드 (`widgets/price-chart/PriceLineChart.tsx`)

- period 타입에 `"custom"` 추가, 탭 목록에 "기간" 추가.
- **1일 탭**: 탭 우측에 날짜 컨트롤 — 날짜 입력 + ◀/▶(이전/다음 거래일) 버튼. 미래 날짜 비활성.
  - 선택 날짜 = 오늘 → 기존 동작(WebSocket 실시간, "실시간" 배지).
  - 과거 날짜 → `getChart(code, "1d", { date })` 정적 조회. WebSocket 미연결, "실시간" 배지 숨김.
- **기간 탭**: `shared/ui/DateRangeFilter` 재사용, from~to 입력 → `getChart(code, "custom", { from, to })` 일봉.
- 1주/1달/1년 탭은 변경 없음.
- `stockApi.getChart(code, period, opts?)` — `opts`에 `date`/`from`/`to` 추가.
- `StockDetailPage`의 "{today} 기준" 라벨이 차트에서 선택한 날짜를 반영.

### 데이터 흐름

날짜 컨트롤 → react-query `queryKey`에 date/range 포함 → `GET /stocks/{code}/chart` →
`get_chart_data` 분기 → KIS API → `ChartPoint[]` 렌더링.

### 예외 처리

- 미래 날짜: 날짜 피커에서 선택 비활성.
- 휴장일·데이터 없음: KIS 빈 응답 → 기존 `EmptyState`("차트 데이터가 없습니다").
- KIS 실패: 1일 당일은 기존 DB 폴백 유지. 과거일·기간 조회는 빈 결과 + EmptyState.
- 기간 상한: 백엔드에서 최대 2년으로 클램프.

### 테스트

- BE (`backend/tests/` 미러 구조): `get_chart_data`의 date/range 분기, KIS 신규 메서드는
  KIS 응답을 모킹하여 검증.
- FE: `npx tsc -b` 통과 (Docker 빌드와 동일, 필수).

## 구현 시 확정할 사항

- KIS 주식일별분봉조회의 정확한 TR id·요청 파라미터·output 필드 —
  구현 착수 시 KIS 공식 `open-trading-api` GitHub 예제로 확정한다.
