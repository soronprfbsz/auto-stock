# Wise UI 디자인 시스템 + 대시보드 재구축 — 설계 문서

- 날짜: 2026-05-20
- 상태: 승인됨
- 핸드오프 자료: `frontend/_AS_ Wise UI.zip` (`design_handoff_dashboard_v2/`) — README/위젯 JSX/CSS는 픽셀 단위 사양의 원본 진실. 본 문서는 프로젝트 구조에 맞춘 구현 결정을 정리한다.

## 배경

현재 대시보드(`src/pages/dashboard/DashboardPage.tsx`)는 위젯 5개로 구성되어 있고, 디자인 토큰은 `@theme { --color-bg, --color-card, --color-tx, --color-gold ... }` 셋이다. 핸드오프는 Wise 디자인 언어 기반의 새 토큰·레이아웃·위젯 셋을 제시한다 — 더 강한 시각적 위계(Hero·Bento·Rope·Heatmap·Timeline), 의미론적 토큰(`--surface`/`--text`/`--line`), 한국 증시 색 관습(상승=빨강, 하락=파랑) 유지.

## 목표 (Phase 1)

1. 핸드오프 토큰 셋을 `src/app/styles/global.css`에 즉시 전면 적용. 기존 토큰명 alias 없이 전체 codemod로 교체.
2. 대시보드 홈을 `dashboard-v2` 레이아웃으로 재구축 — Topbar / Hero / Bento(4) / Strategy rope / Today-by-stock / Holdings heatmap / Execution timeline.
3. 30일 자산 곡선 endpoint 추가 (`GET /portfolios/equity-curve?days=30`), Hero sparkline에 바인딩.
4. 사이드바·기존 잔존 위젯은 신규 토큰으로 리스킨만 (구조 변경 없음).
5. `<html data-theme="dark">` 고정. 라이트 분기는 Phase 2.

## 비목표 (Phase 2 이후)

- 라이트 테마 분기 / `[data-theme="light"]` 룰셋.
- 사용자 설정 UI (브랜드 컬러·반경·폰트 픽커 — 핸드오프의 Tweaks-panel).
- 사이드바 구조 변경.
- 일일 스냅샷 테이블 도입 (Phase 1의 equity-curve는 `trade` 테이블 기반 시뮬레이션).
- 라이트 모드용 `brandInk` 컬러 자동 산출 UI 노출.

## 설계

### 1. 디자인 토큰 (`src/app/styles/global.css`)

기존 `@theme` 블록 전부 교체. **별칭 없이 즉시 전환**.

`@theme` (Tailwind v4 → 유틸 자동 생성):

```css
@theme {
  /* Wise palette */
  --color-primary: #9fe870;
  --color-primary-active: #cdffad;
  --color-primary-pale: #e2f6d5;

  --color-ink: #0e0f0c;
  --color-canvas: #ffffff;
  --color-canvas-soft: #e8ebe6;
  --color-body: #454745;
  --color-mute: #868685;

  --color-positive: #2ead4b;
  --color-negative: #d03238;
  --color-cyan: #38c8ff;
  --color-warning: #ffd11a;

  /* 한국 증시 컨벤션: 빨강=상승, 파랑=하락 */
  --color-up: var(--color-negative);
  --color-down: var(--color-cyan);
}
```

`:root` (다크 기본값, `[data-theme="dark"]`와 동치 — 라이트는 Phase 2):

```css
:root {
  --bg: #0c0d0a;
  --surface: #181a16;
  --surface-2: #14160f;
  --text: #f4f5ef;
  --text-2: #b8bbae;
  --text-3: #797b71;
  --line: rgba(255, 255, 255, 0.07);
  --line-strong: rgba(255, 255, 255, 0.16);
  --chip-bg: rgba(255, 255, 255, 0.05);

  /* 튜닝 가능 (핸드오프 기본값) */
  --brand: #ff7849;
  --brand-ink: #0e0f0c;
  --r: 8px;
  --r-card: var(--r);
  --r-pill: 9999px;
  --font-display: 'Manrope', 'Pretendard Variable', 'Inter', sans-serif;
}
```

표면/텍스트 토큰은 Tailwind 유틸이 필요하면 `@theme`에 별도 색 토큰으로도 노출 (`--color-surface: var(--surface)` 등 — 이름 충돌 없도록 `--color-bg/--color-text/--color-line/--color-text-2` 형태로 정의해 `bg-bg`/`text-text`/`border-line` 유틸 생성).

### 토큰 이름 마이그레이션 매핑 (codemod)

| 기존 CSS 변수 | 신규 |
|---|---|
| `--color-bg` | `--bg` |
| `--color-card` | `--surface` |
| `--color-card-hover` | 제거 (`hover:bg-chip` 또는 직접 합성) |
| `--color-elevated` | `--surface-2` |
| `--color-border` | `--line` |
| `--color-border-focus` | 제거 (`var(--brand)` 직접) |
| `--color-tx` | `--text` |
| `--color-tx-2` | `--text-2` |
| `--color-tx-3` | `--text-3` |
| `--color-gold` | `--brand` |
| `--color-red` | `--color-negative` (`--color-up` 별칭) |
| `--color-green` | `--color-positive` |
| `--color-blue` | `--color-cyan` (`--color-down` 별칭) |
| `--color-amber` | `--color-warning` |

Tailwind 클래스 일괄 치환 (`sed`로 codemod):

| 기존 | 신규 |
|---|---|
| `bg-card` | `bg-surface` |
| `bg-card-hover` | `hover:bg-chip` (수동 정리) |
| `bg-elevated` | `bg-surface-2` |
| `border-border` | `border-line` |
| `border-border-focus` | `border-brand` |
| `text-tx` | `text-text` |
| `text-tx-2` | `text-text-2` |
| `text-tx-3` | `text-text-3` |
| `text-gold` / `bg-gold` / `border-gold` / `focus:border-gold` | `text-brand` / `bg-brand` / `border-brand` / `focus:border-brand` |
| `bg-gold/15` | `bg-brand/15` (opacity 유지) |
| `text-red` | `text-up` |
| `text-green` | `text-positive` |
| `text-blue` | `text-down` |
| `bg-red` | `bg-negative` (또는 `bg-up`) — 직접 색 사용처는 시맨틱 의도 확인 후 매핑 |
| `bg-green` | `bg-positive` |
| `bg-blue` | `bg-down` (또는 `bg-cyan`) |
| `text-amber` / `bg-amber` | `text-warning` / `bg-warning` |
| `bg-bg` | 유지 |

`.ui-card`, `.c-up`, `.c-down`, `.num` 등 글로벌 유틸은 신규 토큰으로 재정의.

검증: `rg '\-\-color-(bg|card|elevated|border|tx|gold|red|green|blue|amber)\b' src/` 결과 0건. 빌드·타입체크·린트 통과.

### 2. 신규 / 삭제 / 유지 위젯

**신규** (`src/widgets/`):

| 위젯 | 책임 |
|---|---|
| `dashboard-topbar/` | 페이지 제목·서브타이틀, 엔진 pill(데이터 수집/매매), 모드 스위치(모의/실전), 시작/중지 — 기존 `engine-status`의 mutation·polling 흡수. |
| `hero-net-asset/` | 56px 자산 숫자 + delta chip + 30일 sparkline + footer 3컬럼(평가금액/예수금/현금 비중). |
| `today-bento/` | 4-tile 2×2. 1번 타일(오늘 손익)만 `--brand` 강조, 나머지는 `--surface-2`. |
| `strategy-rope/` | 활성 전략 가로 막대 (flex 비례). 색: momentum=`#d03238`, value=`#2ead4b`, dividend=`#38c8ff`. |
| `today-by-stock/` | 종목별 손익 리스트, 3-col grid `1fr auto auto`. |
| `holdings-heatmap/` | flex-wrap 히트맵, `flex-grow: weight*100`, 손익률 ramp `0.10→0.65` alpha. |
| `execution-timeline/` | vertical timeline, 3-col grid `110px\|1fr\|auto`. KIS executions + DB trades 유니온. |

**삭제** (`src/widgets/`):
- `portfolio-summary/`, `performance-summary/`, `today-summary/`, `holdings-summary/` — DashboardPage 단독 사용. 디렉토리째 제거.

**유지 (리스킨만)**:
- `sidebar/` — 토큰만 교체.
- `trade-table/` — `pages/trade-history`에서 사용. 토큰만 교체.
- `engine-status/` — 로직이 신규 topbar로 흡수되면 import 0건일 때 삭제, 그 외엔 유지.

**공통 atoms** (`src/shared/ui/`):
- `Sparkline.tsx` — SVG path 단순 컴포넌트. 핸드오프 `dashboard-shared.jsx → Sparkline` 이식.
- `StrategyChip.tsx` — 전략 라벨 칩.
- `EnginePill.tsx` — pulsing-dot pill.

**유틸** (`src/shared/lib/`):
- `brandInk.ts` — `brandInk(hex) → string` (핸드오프 `app.jsx → brandInk()` 이식). 휘도 기반 `#0e0f0c` 또는 `#f4f5ef` 반환.

### 3. 백엔드 — 30일 자산 곡선

**신규 엔드포인트**: `GET /api/portfolios/equity-curve?days=30`

```python
# backend/app/domains/portfolio/routers.py
@router.get("/equity-curve", response_model=ListResponse[EquityCurvePoint])
async def get_equity_curve(days: int = Query(default=30, ge=1, le=365), ...):
    items = await PortfolioService.get_equity_curve(days)
    return ListResponse(items=items)
```

**스키마**:
```python
class EquityCurvePoint(CamelModel):
    date: str         # YYYY-MM-DD
    net_asset: int    # KRW
```

**서비스 로직** (`backend/app/domains/portfolio/services.py`):

```python
async def get_equity_curve(self, days: int = 30) -> list[EquityCurvePoint]:
    """trade 테이블 기반 days일 net-asset 시뮬레이션.

    1. 현재 net_asset = 잔고 합계 (예수금 + 평가금).
    2. 일자별 cashflow_delta = Σ(매도 amount) - Σ(매수 amount).
    3. net_asset(day=N-k) = net_asset(today) - Σ_{t > day} cashflow_delta(t).
    4. days 구간 모든 날짜 채움. 거래 없는 날은 직전 값 carry.

    KIS 시세 의존 없음 (보유 평가금 변동은 무시 — 실현 손익 곡선의 근사,
    Phase 1 단순화).
    """
```

**테스트** (`backend/tests/domains/portfolio/test_equity_curve.py`): 빈 trade / 단일 일자 / 30일 분포 — 3 케이스.

### 4. 대시보드 페이지 (`src/pages/dashboard/DashboardPage.tsx`)

```tsx
<div className="flex flex-col h-full">
  <DashboardTopbar />
  <main className="px-6 md:px-9 py-6 pb-16 space-y-4">
    <div className="grid grid-cols-[1.65fr_1fr] gap-4">
      <HeroNetAsset />
      <TodayBento />
    </div>
    <StrategyRope />
    <div className="grid grid-cols-[1.25fr_1fr] gap-4">
      <TodayByStock />
      <HoldingsHeatmap />
    </div>
    <ExecutionTimeline />
  </main>
</div>
```

레이아웃·간격·padding·radius는 핸드오프 README §Top-level layout 그대로.

### 5. 데이터 바인딩

| 위젯 | 훅 / 엔드포인트 |
|---|---|
| DashboardTopbar | `dashboardApi.getStatus`, `systemApi.getEngineStatus`, `systemApi.getTradingMode`, `strategyApi.getList` (기존 EngineStatus 로직) |
| HeroNetAsset | `portfolioApi.getBalance()` + **신규 `portfolioApi.getEquityCurve(30)`** |
| TodayBento | `portfolioApi.getTodayTrades()` |
| StrategyRope | `strategyApi.getList()` → `is_active=true` 필터 |
| TodayByStock | `tradeApi.getStatsByStock({ period: "today" })` |
| HoldingsHeatmap | `portfolioApi.getBalance().items[]` |
| ExecutionTimeline | `portfolioApi.getExecutions()` + `tradeApi.getList({ from: today, to: today })` 유니온 (기존 `trade-table` 로직 추출) |

서버 상태 100% React Query. 클라이언트 상태 없음. 새 훅은 `usePortfolioEquityCurve(days=30)` 하나.

### 6. 로딩 / 빈 / 에러

- 각 위젯: `isLoading → <Spinner size="sm" />`, 빈 데이터 → `<EmptyState message="..." />`, `isError → inline 에러 텍스트`.
- equity-curve 비어 있으면 sparkline 영역에 "데이터 수집 중" 캡션.
- 모드 스위치는 클릭 시 `window.confirm()` (기존 EngineStatus 패턴 보존).

### 7. 폰트 / 아이콘 / 애셋

- 폰트: Manrope(Google), Pretendard Variable(jsdelivr), Inter(Google). 일단 CDN — 프로덕션 self-host는 Phase 2.
- 아이콘: `lucide-react`(기존). 핸드오프의 인라인 SVG 재구현 금지 — 매핑: activity / play / square / pause / trending-up / chevron-right / settings / sun / moon 등.

### 8. 테스트 / 검증

- 백엔드: equity-curve 단위 테스트 3 케이스 (`pytest tests/domains/portfolio/test_equity_curve.py -v` 통과).
- 프론트: `npx tsc -b` 통과 필수. 신규 위젯은 props/empty state 렌더 테스트 1~2개 (vitest).
- 회귀: `rg '\-\-color-(bg|card|elevated|border|tx|gold|red|green|blue|amber)\b' src/` 0건.
- 비주얼: 대시보드 / 종목 상세 / 거래 이력 / 전략 / 스크리너 / 시스템 — 6개 페이지 수동 점검.

## 구현 시 확정할 사항

- 핸드오프 `dashboard-v2.jsx` / `styles.css`(`v2-*` 접두)의 정확한 컴포넌트 anatomy(클래스명·인라인 스타일)은 zip을 임시 디렉토리에 풀어 그대로 참고.
- 일부 직접 색상(`bg-red`/`bg-green`/`bg-blue`) codemod 대응은 사용처마다 시맨틱(매수=빨강/매도=파랑 vs 의미 무관 차트색) 의도를 확인해 매핑할 것.
