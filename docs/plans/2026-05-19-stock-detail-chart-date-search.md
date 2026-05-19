# 종목 상세 차트 기간 검색 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 종목 상세 차트에서 특정 과거일의 분봉과 사용자 지정 기간의 일봉을 조회할 수 있게 한다.

**Architecture:** 백엔드는 KIS 기간별 API(`inquire-daily-itemchartprice`)와 과거일 분봉 API를 호출하는 클라이언트 메서드를 추가하고, `/stocks/{code}/chart`에 선택적 `date`/`from`/`to` 파라미터를 더해 분기한다. 프론트는 기존 1일/1주/1달/1년 탭을 유지한 채 1일 탭에 날짜 컨트롤을, 신규 "기간" 탭에 범위 선택을 붙인다.

**Tech Stack:** FastAPI · SQLAlchemy · pytest / React · TypeScript · TanStack Query · recharts

설계 문서: `docs/specs/2026-05-19-stock-detail-chart-date-search-design.md`

---

## File Structure

- `backend/app/external/kis/constants.py` — KIS 신규 경로/tr_id 등록 (수정)
- `backend/app/external/kis/domestic_stock.py` — `get_daily_price_range`, `get_minutes_by_date` 추가 (수정)
- `backend/app/domains/stock/schemas.py` — `ChartPeriod.CUSTOM` 추가 (수정)
- `backend/app/domains/stock/services.py` — `get_chart_data` 분기 확장 (수정)
- `backend/app/domains/stock/routers.py` — chart 엔드포인트에 쿼리 파라미터 추가 (수정)
- `backend/tests/domains/stock/test_chart_service.py` — 서비스 분기 테스트 (신규)
- `backend/tests/external/kis/test_domestic_stock_chart.py` — KIS 메서드 테스트 (신규)
- `frontend/src/entities/stock/api/stockApi.ts` — `getChart` 시그니처 확장 (수정)
- `frontend/src/widgets/price-chart/PriceLineChart.tsx` — 날짜 컨트롤 + 기간 탭 (수정)

---

## Task 1: KIS 클라이언트 — 기간별 일봉 조회

**Files:**
- Modify: `backend/app/external/kis/constants.py`
- Modify: `backend/app/external/kis/domestic_stock.py`
- Test: `backend/tests/external/kis/test_domestic_stock_chart.py`

- [ ] **Step 1: KIS 경로/tr_id 등록**

`constants.py`의 `API_PATHS` dict에 추가:

```python
    "daily_itemchartprice": "/uapi/domestic-stock/v1/quotations/inquire-daily-itemchartprice",
```

`TR_ID_MAP`의 `# 시세` 블록에 추가:

```python
    "daily_itemchartprice": {"real": "FHKST03010100", "mock": "FHKST03010100"},
```

- [ ] **Step 2: 실패하는 테스트 작성**

`backend/tests/external/kis/test_domestic_stock_chart.py` 생성:

```python
from unittest.mock import AsyncMock

import pytest

from app.external.kis.domestic_stock import KisDomesticStock


def _make_kis(monkeypatch, output2):
    kis = KisDomesticStock.__new__(KisDomesticStock)
    client = AsyncMock()
    client.get = AsyncMock(return_value={"output2": output2})
    kis._client = client
    return kis, client


@pytest.mark.asyncio
async def test_get_daily_price_range_maps_and_filters(monkeypatch):
    kis, client = _make_kis(
        monkeypatch,
        [
            {"stck_bsop_date": "20260518", "stck_clpr": "1100", "stck_oprc": "1000",
             "stck_hgpr": "1200", "stck_lwpr": "990", "acml_vol": "5000"},
            {"stck_bsop_date": "", "stck_clpr": "0"},  # 빈 날짜 → 제외
        ],
    )
    result = await kis.get_daily_price_range("005930", "20260501", "20260518")
    assert len(result) == 1
    assert result[0].date == "20260518"
    assert result[0].close_price == 1100
    assert client.get.await_count == 1
```

- [ ] **Step 3: 테스트 실패 확인**

Run: `cd backend && pytest tests/external/kis/test_domestic_stock_chart.py::test_get_daily_price_range_maps_and_filters -v`
Expected: FAIL — `AttributeError: ... 'get_daily_price_range'`

- [ ] **Step 4: `get_daily_price_range` 구현**

`domestic_stock.py`의 `get_daily_price` 메서드 바로 아래에 추가:

```python
    async def get_daily_price_range(
        self, stock_code: str, start_date: str, end_date: str, period: str = "D"
    ) -> list[DailyPrice]:
        """기간 지정 일/주/월봉 조회 (inquire-daily-itemchartprice).

        start_date/end_date: YYYYMMDD. KIS는 한 호출에 최대 100건 반환하므로,
        end_date 를 거슬러 100건 단위로 페이지네이션한다. 최대 2년치로 제한.
        """
        from datetime import datetime, timedelta

        max_start = (datetime.strptime(end_date, "%Y%m%d") - timedelta(days=730)).strftime("%Y%m%d")
        effective_start = max(start_date, max_start)

        merged: dict[str, DailyPrice] = {}
        cursor_end = end_date
        for _ in range(10):  # 100건 × 10 = 1000건 안전장치
            params = {
                "fid_cond_mrkt_div_code": "J",
                "fid_input_iscd": stock_code,
                "fid_input_date_1": effective_start,
                "fid_input_date_2": cursor_end,
                "fid_period_div_code": period,
                "fid_org_adj_prc": "0",
            }
            data = await self._client.get(
                API_PATHS["daily_itemchartprice"], "daily_itemchartprice", params=params
            )
            items = [i for i in data.get("output2", []) if i.get("stck_bsop_date")]
            if not items:
                break
            for item in items:
                merged[item["stck_bsop_date"]] = DailyPrice(
                    date=item.get("stck_bsop_date", ""),
                    close_price=int(item.get("stck_clpr", 0) or 0),
                    open_price=int(item.get("stck_oprc", 0) or 0),
                    high_price=int(item.get("stck_hgpr", 0) or 0),
                    low_price=int(item.get("stck_lwpr", 0) or 0),
                    volume=int(item.get("acml_vol", 0) or 0),
                )
            earliest = min(item["stck_bsop_date"] for item in items)
            if earliest <= effective_start or len(items) < 100:
                break
            prev = (datetime.strptime(earliest, "%Y%m%d") - timedelta(days=1)).strftime("%Y%m%d")
            cursor_end = prev
        return sorted(merged.values(), key=lambda d: d.date)
```

- [ ] **Step 5: 테스트 통과 확인**

Run: `cd backend && pytest tests/external/kis/test_domestic_stock_chart.py -v`
Expected: PASS

- [ ] **Step 6: 커밋**

```bash
git add backend/app/external/kis/constants.py backend/app/external/kis/domestic_stock.py backend/tests/external/kis/test_domestic_stock_chart.py
git commit -m "feat(kis): add get_daily_price_range for date-bounded daily bars"
```

---

## Task 2: KIS 클라이언트 — 과거일 분봉 조회

**Files:**
- Modify: `backend/app/external/kis/constants.py`
- Modify: `backend/app/external/kis/domestic_stock.py`
- Test: `backend/tests/external/kis/test_domestic_stock_chart.py`

- [ ] **Step 1: KIS 과거일 분봉 API 사양 확인 (research)**

KIS 공식 GitHub `https://github.com/koreainvestment/open-trading-api` 의 국내주식 시세 예제에서
"주식일별분봉조회"(과거 특정일 분봉) 엔드포인트의 정확한 path·tr_id·요청 파라미터·output 필드를
확인한다. 확인 시점 기준 후보: path `/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice`,
tr_id `FHKST03010230`, 날짜 파라미터 `fid_input_date_1`, 시간 파라미터 `fid_input_hour_1`.
output2 분봉 필드는 당일 분봉(`inquire-time-itemchartprice`)과 동일 추정: `stck_cntg_hour`,
`stck_prpr`, `stck_oprc`, `stck_hgpr`, `stck_lwpr`, `cntg_vol`.

확인 결과로 아래 Step 2~5의 path/tr_id/파라미터 키를 확정한다 (기본값과 다르면 수정).

- [ ] **Step 2: KIS 경로/tr_id 등록**

`constants.py`의 `API_PATHS`에 추가 (Step 1 확인값 반영):

```python
    "minute_by_date": "/uapi/domestic-stock/v1/quotations/inquire-time-dailychartprice",
```

`TR_ID_MAP`의 `# 시세` 블록에 추가:

```python
    "minute_by_date": {"real": "FHKST03010230", "mock": "FHKST03010230"},
```

- [ ] **Step 3: 실패하는 테스트 작성**

`backend/tests/external/kis/test_domestic_stock_chart.py` 에 추가:

```python
@pytest.mark.asyncio
async def test_get_minutes_by_date_batches_until_market_open(monkeypatch):
    # 첫 호출: 15:30~15:01, 둘째 호출: 15:00~09:00 (earliest <= 090000 → 종료)
    batch1 = [{"stck_cntg_hour": f"15{m:02d}00", "stck_prpr": "100",
               "stck_oprc": "100", "stck_hgpr": "100", "stck_lwpr": "100",
               "cntg_vol": "10"} for m in range(30, 0, -1)]
    batch2 = [{"stck_cntg_hour": "090000", "stck_prpr": "100",
               "stck_oprc": "100", "stck_hgpr": "100", "stck_lwpr": "100",
               "cntg_vol": "10"}]
    kis = KisDomesticStock.__new__(KisDomesticStock)
    client = AsyncMock()
    client.get = AsyncMock(side_effect=[{"output2": batch1}, {"output2": batch2}])
    kis._client = client

    result = await kis.get_minutes_by_date("005930", "20260518")
    assert result  # 분봉 수집됨
    assert result == sorted(result, key=lambda m: m.time)  # 시간 오름차순
    assert client.get.await_count == 2
```

- [ ] **Step 4: 테스트 실패 확인**

Run: `cd backend && pytest tests/external/kis/test_domestic_stock_chart.py::test_get_minutes_by_date_batches_until_market_open -v`
Expected: FAIL — `AttributeError: ... 'get_minutes_by_date'`

- [ ] **Step 5: `get_minutes_by_date` 구현**

`domestic_stock.py`의 `get_today_full_minutes` 메서드 바로 아래에 추가
(Step 1 확인값으로 path/tr_id/파라미터 키 확정):

```python
    async def get_minutes_by_date(self, stock_code: str, date: str) -> list[MinutePrice]:
        """과거 특정일의 1분봉 조회 (09:00~15:30).

        date: YYYYMMDD. KIS 과거일 분봉 API는 한 호출에 ~30건만 반환하므로,
        get_today_full_minutes 와 동일하게 기준 시각을 거슬러 배치 반복한다.
        """
        all_items: dict[str, MinutePrice] = {}
        end_time = "153000"
        for _ in range(20):  # 30건 × 20 = 10시간 안전장치
            params = {
                "fid_etc_cls_code": "",
                "fid_cond_mrkt_div_code": "J",
                "fid_input_iscd": stock_code,
                "fid_input_date_1": date,
                "fid_input_hour_1": end_time,
                "fid_pw_data_incu_yn": "N",
            }
            data = await self._client.get(
                API_PATHS["minute_by_date"], "minute_by_date", params=params
            )
            batch = [
                MinutePrice(
                    time=item.get("stck_cntg_hour", ""),
                    close_price=int(item.get("stck_prpr", 0) or 0),
                    open_price=int(item.get("stck_oprc", 0) or 0),
                    high_price=int(item.get("stck_hgpr", 0) or 0),
                    low_price=int(item.get("stck_lwpr", 0) or 0),
                    volume=int(item.get("cntg_vol", 0) or 0),
                )
                for item in data.get("output2", [])
                if item.get("stck_cntg_hour")
            ]
            if not batch:
                break
            for m in batch:
                all_items.setdefault(m.time, m)
            earliest = min(m.time for m in batch)
            if earliest <= "090000":
                break
            h, mm = int(earliest[:2]), int(earliest[2:4])
            total_min = h * 60 + mm - 1
            if total_min < 540:  # 09:00
                break
            end_time = f"{total_min // 60:02d}{total_min % 60:02d}00"
        return sorted(all_items.values(), key=lambda x: x.time)
```

- [ ] **Step 6: 테스트 통과 확인**

Run: `cd backend && pytest tests/external/kis/test_domestic_stock_chart.py -v`
Expected: PASS (2 tests)

- [ ] **Step 7: 커밋**

```bash
git add backend/app/external/kis/constants.py backend/app/external/kis/domestic_stock.py backend/tests/external/kis/test_domestic_stock_chart.py
git commit -m "feat(kis): add get_minutes_by_date for past-date intraday bars"
```

---

## Task 3: 백엔드 — 차트 엔드포인트 분기 확장

**Files:**
- Modify: `backend/app/domains/stock/schemas.py`
- Modify: `backend/app/domains/stock/services.py`
- Modify: `backend/app/domains/stock/routers.py`
- Test: `backend/tests/domains/stock/test_chart_service.py`

- [ ] **Step 1: `ChartPeriod.CUSTOM` 추가**

`schemas.py`의 `ChartPeriod` enum에 추가:

```python
    ONE_YEAR = "1y"
    CUSTOM = "custom"
```

- [ ] **Step 2: 실패하는 테스트 작성**

`backend/tests/domains/stock/test_chart_service.py` 생성:

```python
from unittest.mock import AsyncMock, patch

import pytest

from app.domains.stock.schemas import ChartPeriod
from app.domains.stock.services import StockService


@pytest.mark.asyncio
async def test_chart_data_past_date_uses_minutes_by_date():
    fake_minutes = []  # 빈 리스트라도 분기 호출만 검증
    with patch("app.domains.stock.services.create_kis_stock") as mk:
        kis = AsyncMock()
        kis.get_minutes_by_date = AsyncMock(return_value=fake_minutes)
        kis.get_today_full_minutes = AsyncMock(return_value=[])
        mk.return_value = kis
        await StockService.get_chart_data(
            "005930", ChartPeriod.ONE_DAY, AsyncMock(), db=None, date="2026-05-18"
        )
        kis.get_minutes_by_date.assert_awaited_once_with("005930", "20260518")
        kis.get_today_full_minutes.assert_not_awaited()


@pytest.mark.asyncio
async def test_chart_data_range_uses_daily_price_range():
    with patch("app.domains.stock.services.create_kis_stock") as mk:
        kis = AsyncMock()
        kis.get_daily_price_range = AsyncMock(return_value=[])
        mk.return_value = kis
        await StockService.get_chart_data(
            "005930", ChartPeriod.CUSTOM, AsyncMock(), db=None,
            date_from="2026-04-01", date_to="2026-05-01",
        )
        kis.get_daily_price_range.assert_awaited_once_with("005930", "20260401", "20260501")
```

- [ ] **Step 3: 테스트 실패 확인**

Run: `cd backend && pytest tests/domains/stock/test_chart_service.py -v`
Expected: FAIL — `get_chart_data() got an unexpected keyword argument 'date'`

- [ ] **Step 4: `get_chart_data` 시그니처·분기 확장**

`services.py`의 `get_chart_data` 시그니처에 파라미터 추가:

```python
    async def get_chart_data(
        stock_code: str,
        period: ChartPeriod,
        redis_client: aioredis.Redis,
        db: AsyncSession | None = None,
        date: str | None = None,
        date_from: str | None = None,
        date_to: str | None = None,
    ) -> list[ChartPointResponse]:
```

`kis_stock = await create_kis_stock(redis_client)` 바로 다음에 분기 추가:

```python
        # 기간 지정 일봉 (custom 또는 from/to 동시 지정)
        if date_from and date_to:
            start = date_from.replace("-", "")
            end = date_to.replace("-", "")
            daily = await kis_stock.get_daily_price_range(stock_code, start, end)
            return [
                ChartPointResponse(
                    datetime=_format_daily_date(d.date), price=d.close_price, volume=d.volume
                )
                for d in daily
            ]

        # 1일 + 과거 날짜 → 그날의 분봉
        if period == ChartPeriod.ONE_DAY and date:
            from app.common.market.timezone import KST as _KST

            today = datetime.now(_KST).strftime("%Y-%m-%d")
            if date < today:
                minutes = await kis_stock.get_minutes_by_date(stock_code, date.replace("-", ""))
                return [
                    ChartPointResponse(
                        datetime=_format_minute_time_for_date(m.time, date),
                        price=m.close_price,
                        volume=m.volume,
                    )
                    for m in minutes
                ]
```

`_format_minute_time` 아래에 날짜 지정 버전 헬퍼 추가:

```python
def _format_minute_time_for_date(time_str: str, date: str) -> str:
    """분봉 시간(HHMMSS)을 지정 날짜의 ISO 8601 KST 문자열로 변환."""
    if len(time_str) < 6:
        return time_str
    return f"{date}T{time_str[:2]}:{time_str[2:4]}:{time_str[4:6]}+09:00"
```

- [ ] **Step 5: 테스트 통과 확인**

Run: `cd backend && pytest tests/domains/stock/test_chart_service.py -v`
Expected: PASS (2 tests)

- [ ] **Step 6: 라우터에 쿼리 파라미터 추가**

`routers.py`의 `get_stock_chart` 를 수정 (`from`은 파이썬 예약어라 alias 사용):

```python
@router.get("/{stock_code}/chart", response_model=ListResponse[ChartPointResponse])
async def get_stock_chart(
    stock_code: str,
    period: ChartPeriod = Query(default=ChartPeriod.ONE_DAY),
    date: str | None = Query(default=None),
    date_from: str | None = Query(default=None, alias="from"),
    date_to: str | None = Query(default=None, alias="to"),
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """종목 차트 데이터 조회"""
    items = await StockService.get_chart_data(
        stock_code, period, redis_client, db, date=date, date_from=date_from, date_to=date_to
    )
    return ListResponse(items=items)
```

- [ ] **Step 7: 전체 회귀 + 린트 확인**

Run: `cd backend && pytest tests/domains/stock/ tests/external/kis/ -v && ruff check app/domains/stock/ app/external/kis/`
Expected: 전부 PASS, ruff 통과

- [ ] **Step 8: 커밋**

```bash
git add backend/app/domains/stock/ backend/tests/domains/stock/test_chart_service.py
git commit -m "feat(stock): branch chart endpoint on date and date-range params"
```

---

## Task 4: 프론트엔드 — stockApi.getChart 확장

**Files:**
- Modify: `frontend/src/entities/stock/api/stockApi.ts`

- [ ] **Step 1: `getChart` 시그니처 확장**

`stockApi.ts`의 `getChart` 를 교체:

```typescript
    getChart: (
        stockCode: string,
        period: string,
        opts?: { date?: string; from?: string; to?: string },
    ) =>
        apiClient.get<ListResponse<ChartPoint>>(`/stocks/${stockCode}/chart`, {
            params: { period, ...opts },
        }),
```

- [ ] **Step 2: 타입체크**

Run: `cd frontend && npx tsc -b`
Expected: 에러 없음

- [ ] **Step 3: 커밋**

```bash
git add frontend/src/entities/stock/api/stockApi.ts
git commit -m "feat(stock): accept date/from/to options in getChart"
```

---

## Task 5: 프론트엔드 — PriceLineChart 날짜 컨트롤 + 기간 탭

**Files:**
- Modify: `frontend/src/widgets/price-chart/PriceLineChart.tsx`

- [ ] **Step 1: period 목록·타입에 custom 추가**

`PERIODS` 상수를 교체하고 `MAX_POINTS`/`DISPLAY_POINTS`에 `custom` 추가:

```typescript
const PERIODS = [
  { key: "1d", label: "1일" },
  { key: "1w", label: "1주" },
  { key: "1m", label: "1달" },
  { key: "1y", label: "1년" },
  { key: "custom", label: "기간" },
] as const;

type Period = (typeof PERIODS)[number]["key"];

const MAX_POINTS: Record<Period, number> = {
  "1d": 500, "1w": 7, "1m": 30, "1y": 60, custom: 500,
};

const DISPLAY_POINTS: Record<Period, number> = {
  "1d": 500, "1w": 7, "1m": 30, "1y": 60, custom: 500,
};
```

`formatXAxis` 의 `custom` 처리 — `period === "1y"` 분기 다음 줄(`return d.format("MM/DD")` 전)에는 손대지 않아도 `custom`은 `MM/DD`로 떨어진다. 변경 불필요.

- [ ] **Step 2: 날짜 상태 추가**

`PriceLineChart` 컴포넌트 본문 상단의 `useState` 블록에 추가:

```typescript
  const [selectedDate, setSelectedDate] = useState<string>(() => dayjs().format("YYYY-MM-DD"));
  const [range, setRange] = useState<{ from: string; to: string }>(() => ({
    from: dayjs().subtract(1, "month").format("YYYY-MM-DD"),
    to: dayjs().format("YYYY-MM-DD"),
  }));
  const isToday = selectedDate === dayjs().format("YYYY-MM-DD");
```

- [ ] **Step 3: useQuery — 날짜/범위 반영**

`useQuery` 블록을 교체:

```typescript
  const { data, isLoading } = useQuery({
    queryKey: ["stockChart", stockCode, period, selectedDate, range.from, range.to],
    queryFn: () => {
      if (period === "custom") {
        return stockApi.getChart(stockCode, "custom", { from: range.from, to: range.to }).then((r) => r.data);
      }
      if (period === "1d" && !isToday) {
        return stockApi.getChart(stockCode, "1d", { date: selectedDate }).then((r) => r.data);
      }
      return stockApi.getChart(stockCode, period).then((r) => r.data);
    },
  });
```

- [ ] **Step 4: WebSocket — 과거일 1일은 실시간 비활성**

WebSocket `useEffect` 첫 줄의 조건을 교체:

```typescript
    if (period !== "1d" || !isToday) {
      setWsConnected(false);
      return;
    }
```

그리고 같은 `useEffect`의 의존성 배열에 `isToday` 추가: `[stockCode, period, isToday]`.

- [ ] **Step 5: 날짜 컨트롤 UI 추가**

period 탭 줄(`<div className="flex gap-1.5">...</div>`)과 실시간 배지 사이에 삽입.
1일 탭일 때 날짜 피커 + 이전/다음 버튼, custom 탭일 때 범위 입력:

```tsx
        {period === "1d" && (
          <div className="flex items-center gap-1 ml-2">
            <button
              onClick={() => setSelectedDate((d) => dayjs(d).subtract(1, "day").format("YYYY-MM-DD"))}
              className="px-1.5 py-1 rounded text-tx-3 hover:text-tx hover:bg-elevated"
              aria-label="이전 날짜"
            >
              ◀
            </button>
            <input
              type="date"
              value={selectedDate}
              max={dayjs().format("YYYY-MM-DD")}
              onChange={(e) => setSelectedDate(e.target.value)}
              className="bg-elevated text-tx-2 text-xs rounded px-2 py-1 border border-border"
            />
            <button
              onClick={() => setSelectedDate((d) => {
                const next = dayjs(d).add(1, "day");
                return next.isAfter(dayjs(), "day") ? d : next.format("YYYY-MM-DD");
              })}
              disabled={isToday}
              className="px-1.5 py-1 rounded text-tx-3 hover:text-tx hover:bg-elevated disabled:opacity-30"
              aria-label="다음 날짜"
            >
              ▶
            </button>
          </div>
        )}
        {period === "custom" && (
          <div className="flex items-center gap-1 ml-2">
            <input
              type="date"
              value={range.from}
              max={range.to}
              onChange={(e) => setRange((r) => ({ ...r, from: e.target.value }))}
              className="bg-elevated text-tx-2 text-xs rounded px-2 py-1 border border-border"
            />
            <span className="text-tx-3 text-xs">~</span>
            <input
              type="date"
              value={range.to}
              min={range.from}
              max={dayjs().format("YYYY-MM-DD")}
              onChange={(e) => setRange((r) => ({ ...r, to: e.target.value }))}
              className="bg-elevated text-tx-2 text-xs rounded px-2 py-1 border border-border"
            />
          </div>
        )}
```

- [ ] **Step 6: 실시간 배지 조건 수정**

`{period === "1d" && (` 로 시작하는 Badge 블록의 조건을 `{period === "1d" && isToday && (` 로 변경.

- [ ] **Step 7: handlePeriodChange — 1d 복귀 시 오늘로 초기화**

`handlePeriodChange` 를 교체:

```typescript
  const handlePeriodChange = useCallback((p: Period) => {
    setPeriod(p);
    setLiveData([]);
    if (p === "1d") setSelectedDate(dayjs().format("YYYY-MM-DD"));
  }, []);
```

- [ ] **Step 8: 타입체크 + 빌드**

Run: `cd frontend && npx tsc -b && npm run build`
Expected: 에러 없음

- [ ] **Step 9: 커밋**

```bash
git add frontend/src/widgets/price-chart/PriceLineChart.tsx
git commit -m "feat(price-chart): add past-date and date-range chart lookup"
```

---

## Task 6: 통합 확인

**Files:** 없음 (검증 전용)

- [ ] **Step 1: 백엔드 전체 테스트**

Run: `cd backend && pytest tests/domains/stock/ tests/external/kis/ -v`
Expected: 전부 PASS

- [ ] **Step 2: 프론트 타입체크**

Run: `cd frontend && npx tsc -b`
Expected: 에러 없음

- [ ] **Step 3: 수동 확인 (개발 서버)**

종목 상세 화면에서:
- 1일 탭 → ◀ 버튼으로 어제 선택 → 어제 분봉 차트 표시, "실시간" 배지 사라짐.
- 미래 날짜 선택 불가(▶ 비활성, date input max=오늘).
- 기간 탭 → from~to 지정 → 해당 구간 일봉 표시.
- 휴장일 선택 → "차트 데이터가 없습니다" EmptyState.

- [ ] **Step 4: 최종 커밋 (변경 있을 시)**

```bash
git add -A
git commit -m "chore(stock): finalize chart date-search integration"
```

---

## Self-Review 결과

- **Spec coverage:** 과거일 분봉(Task 2,3,5) / 기간 일봉(Task 1,3,5) / 1주·1달·1년·1일 실시간 유지(Task 5 — 기존 분기 보존) / 예외(미래일 비활성·EmptyState, Task 5) — 모두 태스크에 대응.
- **Placeholder scan:** KIS 과거일 분봉 API 사양은 Task 2 Step 1의 명시적 research 단계로 처리 (TBD 아님).
- **Type consistency:** `get_chart_data`의 `date`/`date_from`/`date_to` 키가 Task 3 시그니처·라우터·프론트 `getChart` opts(`date`/`from`/`to`)와 정합. KIS 메서드명 `get_daily_price_range`/`get_minutes_by_date`가 Task 1·2 정의와 Task 3 호출에서 일치.
