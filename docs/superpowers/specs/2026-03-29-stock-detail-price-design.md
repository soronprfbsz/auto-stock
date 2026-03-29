# 종목 상세 페이지 — 실시간 가격 및 차트 조회

## 요약

등록된 감시 종목의 실시간 현재가, 과거 가격 차트, 주요 시세 스탯을 조회하는 종목 상세 페이지를 구현한다.

## 아키텍처

```
/stocks/:stockCode 페이지
  ├── PriceHeader ──── WebSocket /api/ws/ticks (실시간 틱 필터링)
  ├── PriceLineChart ── GET /api/stocks/{code}/chart?period=1d|1w|1m|3m
  └── StatCards ─────── GET /api/stocks/{code}/price (KIS API 직접)
```

- 현재가: WebSocket 실시간 수신, stock_code 매칭 필터
- 차트: 기간별 HTTP 요청 (1d=분봉, 1w/1m/3m=일봉)
- 스탯: 페이지 진입 시 1회 + 30초 폴링

## 백엔드 API

### GET /api/stocks/{stock_code}/price

KIS API `get_price()` 호출. 기존 `StockPriceResponse` 스키마 활용.

응답:
```json
{
  "stockCode": "005930",
  "stockName": "삼성전자",
  "currentPrice": 72400,
  "changePrice": 1200,
  "changeRate": 1.68,
  "volume": 12345678,
  "openPrice": 71500,
  "highPrice": 72800,
  "lowPrice": 71200
}
```

### GET /api/stocks/{stock_code}/chart?period=1d|1w|1m|3m

- `1d`: KIS `get_minute_chart()` — 당일 분봉
- `1w|1m|3m`: KIS `get_daily_price()` — 기간별 일봉 필터

응답:
```json
{
  "items": [
    { "datetime": "2026-03-29T09:01:00Z", "price": 72400, "volume": 34567 }
  ]
}
```

### 에러 처리

- 미등록 종목: 404 STOCK_NOT_FOUND
- KIS API 실패: 502 KIS_API_ERROR
- 장 외 분봉: 빈 배열 반환

## 프론트엔드

### 라우트

`/stocks/:stockCode` → `pages/stock-detail/StockDetailPage.tsx` (lazy, `export function Component()`)

### 컴포넌트 구조

| 컴포넌트 | 레이어 | 역할 |
|----------|--------|------|
| StockDetailPage | pages | 레이아웃 조합, 라우트 파라미터 처리 |
| PriceHeader | widgets | 실시간 현재가 + 등락률 (WebSocket) |
| PriceLineChart | widgets | recharts 라인 차트 + 기간 탭 |
| entities/stock/api.ts | entities | getPrice(), getChart() 추가 |
| entities/stock/model.ts | entities | ChartPoint 타입 추가 |

### UI 레이아웃

```
┌──────────────────────────────────────────┐
│ ← 종목 관리  │  삼성전자  005930          │
├──────────────────────────────────────────┤
│  72,400원      +1,200 (+1.68%)  ●실시간  │
├──────────────────────────────────────────┤
│ [1일] [1주] [1달] [3달]                   │
│  ┌────────────────────────────────────┐  │
│  │        recharts 라인 차트           │  │
│  └────────────────────────────────────┘  │
├──────────────────────────────────────────┤
│ ┌────┐ ┌────┐ ┌────┐ ┌──────┐          │
│ │시가 │ │고가 │ │저가 │ │거래량 │          │
│ └────┘ └────┘ └────┘ └──────┘          │
└──────────────────────────────────────────┘
```

### WebSocket 연동

- 기존 `/api/ws/ticks` 활용
- 메시지에서 현재 종목 stock_code만 필터
- 연결 상태: 녹색 pulse = 실시간, 회색 = 대기

### 종목 관리 페이지 연결

종목 목록 테이블의 종목코드/종목명 클릭 → `/stocks/{stockCode}` 이동 (react-router Link)
