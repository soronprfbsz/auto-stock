# Wise UI Dashboard Redesign Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Migrate the frontend to the Wise UI design tokens (immediate, no aliases) and rebuild the dashboard home with 7 new widgets backed by existing React Query hooks plus a new 30-day equity-curve endpoint.

**Architecture:** Tailwind v4 `@theme` block is rewritten with the new token set, all `--color-*` references and `bg-card`/`text-tx`/`border-border`/`text-gold`/etc. Tailwind utilities are codemod-replaced in one atomic step. Seven new FSD widgets under `frontend/src/widgets/` are wired to existing hooks; four obsolete widgets are deleted. A single backend endpoint `GET /portfolios/equity-curve` returns 30-day net-asset points computed from the `trade` table.

**Tech Stack:** Vite + React + TypeScript + Tailwind v4, TanStack Query, recharts, lucide-react / FastAPI + SQLAlchemy + pytest

Spec: `docs/specs/2026-05-20-wise-ui-dashboard-redesign-design.md`
Design handoff (source of truth for pixel detail): `frontend/_AS_ Wise UI.zip` (`design_handoff_dashboard_v2/`)

---

## File Structure

**Backend**
- Modify: `backend/app/domains/portfolio/schemas.py` — add `EquityCurvePoint`.
- Modify: `backend/app/domains/portfolio/services.py` — add `PortfolioService.get_equity_curve`.
- Modify: `backend/app/domains/portfolio/routers.py` — add `GET /equity-curve`.
- Create: `backend/tests/domains/portfolio/test_equity_curve.py`.

**Frontend — shared atoms / utils**
- Create: `frontend/src/shared/lib/brandInk.ts`.
- Create: `frontend/src/shared/ui/Sparkline.tsx`.
- Create: `frontend/src/shared/ui/StrategyChip.tsx`.
- Create: `frontend/src/shared/ui/EnginePill.tsx`.

**Frontend — entity / API**
- Modify: `frontend/src/entities/portfolio/api/portfolioApi.ts` — add `getEquityCurve(days)`.
- Modify: `frontend/src/entities/portfolio/model/types.ts` — add `EquityCurvePoint`.

**Frontend — design tokens**
- Modify: `frontend/src/app/styles/global.css` — replace `@theme` block + global utilities (`.ui-card`, `.c-up`, `.c-down`, `.num`).
- Codemod: all `frontend/src/**/*.{ts,tsx,css}` — rename Tailwind utility classes and `var(--color-*)` references per the mapping in the spec.

**Frontend — new widgets**
- Create: `frontend/src/widgets/dashboard-topbar/{DashboardTopbar.tsx,index.ts}`.
- Create: `frontend/src/widgets/hero-net-asset/{HeroNetAsset.tsx,index.ts}`.
- Create: `frontend/src/widgets/today-bento/{TodayBento.tsx,index.ts}`.
- Create: `frontend/src/widgets/strategy-rope/{StrategyRope.tsx,index.ts}`.
- Create: `frontend/src/widgets/today-by-stock/{TodayByStock.tsx,index.ts}`.
- Create: `frontend/src/widgets/holdings-heatmap/{HoldingsHeatmap.tsx,index.ts}`.
- Create: `frontend/src/widgets/execution-timeline/{ExecutionTimeline.tsx,index.ts}`.

**Frontend — page wiring / deletions**
- Modify: `frontend/src/pages/dashboard/DashboardPage.tsx` — replace tree.
- Delete: `frontend/src/widgets/portfolio-summary/`, `performance-summary/`, `today-summary/`, `holdings-summary/`, `engine-status/` (only if no remaining imports).

---

## Task 1: Design token migration (atomic)

**Files:**
- Modify: `frontend/src/app/styles/global.css`
- Codemod: all `frontend/src/**/*.{ts,tsx,css}`

This task replaces the token system AND every consumer in one commit. Do not split.

- [ ] **Step 1: Extract the design handoff so it's locally available**

```bash
mkdir -p /tmp/wise-ui && unzip -o "frontend/_AS_ Wise UI.zip" -d /tmp/wise-ui > /dev/null
ls /tmp/wise-ui/design_handoff_dashboard_v2/
```

You'll need `styles.css` and `dashboard-shared.jsx`/`dashboard-v2.jsx` as visual references in later tasks.

- [ ] **Step 2: Rewrite `frontend/src/app/styles/global.css`**

Replace the entire `@theme` block and adjust the global utility classes. The full new content for the top half of the file:

```css
@import "tailwindcss";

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

  /* Korean stock convention: red = up, blue = down */
  --color-up: var(--color-negative);
  --color-down: var(--color-cyan);

  /* Surface / text tokens — exposed as Tailwind utilities (bg-bg, text-text, border-line, etc.) */
  --color-bg: #0c0d0a;
  --color-surface: #181a16;
  --color-surface-2: #14160f;
  --color-text: #f4f5ef;
  --color-text-2: #b8bbae;
  --color-text-3: #797b71;
  --color-line: rgba(255, 255, 255, 0.07);
  --color-line-strong: rgba(255, 255, 255, 0.16);
  --color-chip: rgba(255, 255, 255, 0.05);

  --color-brand: #ff7849;
  --color-brand-ink: #0e0f0c;

  --font-sans: "Pretendard Variable", Pretendard, -apple-system, BlinkMacSystemFont, system-ui, sans-serif;
  --font-display: 'Manrope', 'Pretendard Variable', 'Inter', sans-serif;
  --font-mono: "SF Mono", "Cascadia Code", "Fira Code", Menlo, monospace;
}

:root {
  --r: 8px;
  --r-card: var(--r);
  --r-pill: 9999px;
}

* {
  scrollbar-width: thin;
  scrollbar-color: #333 transparent;
}

body {
  font-family: var(--font-sans);
  font-weight: 400;
  font-size: 14px;
  line-height: 1.6;
  background: var(--color-bg);
  color: var(--color-text);
  -webkit-font-smoothing: antialiased;
}
```

Keep the file's `@keyframes`, `.animate-in`, and any other animation rules unchanged. Update existing global utility classes — replace every reference of an old variable name with its new equivalent:

```css
.ui-card {
  background: var(--color-surface);
  border: 1px solid var(--color-line);
  border-radius: var(--r-card);
}

.c-up   { color: var(--color-up); }
.c-down { color: var(--color-down); }

.num {
  font-variant-numeric: tabular-nums;
  font-feature-settings: "tnum";
}
```

If `global.css` contains other rules using the old vars (`--color-card`, `--color-elevated`, `--color-tx*`, `--color-border`, `--color-border-focus`, `--color-gold`, `--color-red`, `--color-green`, `--color-blue`, `--color-amber`, `--color-card-hover`), rewrite each line by hand using the mapping below.

- [ ] **Step 3: Codemod all `src/**` Tailwind class names and CSS var references**

Run this exact script from the repo root. It uses GNU sed (Linux/WSL).

```bash
cd frontend
SRC=src

# CSS variable references in TS/TSX/CSS
find "$SRC" -type f \( -name '*.ts' -o -name '*.tsx' -o -name '*.css' \) -print0 | xargs -0 sed -i \
  -e 's/--color-card-hover\b/--color-chip/g' \
  -e 's/--color-card\b/--color-surface/g' \
  -e 's/--color-elevated\b/--color-surface-2/g' \
  -e 's/--color-border-focus\b/--color-brand/g' \
  -e 's/--color-border\b/--color-line/g' \
  -e 's/--color-tx-2\b/--color-text-2/g' \
  -e 's/--color-tx-3\b/--color-text-3/g' \
  -e 's/--color-tx\b/--color-text/g' \
  -e 's/--color-gold\b/--color-brand/g' \
  -e 's/--color-red\b/--color-negative/g' \
  -e 's/--color-green\b/--color-positive/g' \
  -e 's/--color-blue\b/--color-cyan/g' \
  -e 's/--color-amber\b/--color-warning/g'

# Tailwind utility class names in TSX/TS strings
find "$SRC" -type f \( -name '*.ts' -o -name '*.tsx' \) -print0 | xargs -0 sed -i -E \
  -e 's/\bbg-card-hover\b/bg-chip/g' \
  -e 's/\bbg-card\b/bg-surface/g' \
  -e 's/\bbg-elevated\b/bg-surface-2/g' \
  -e 's/\bborder-border-focus\b/border-brand/g' \
  -e 's/\bborder-border\b/border-line/g' \
  -e 's/\btext-tx-2\b/text-text-2/g' \
  -e 's/\btext-tx-3\b/text-text-3/g' \
  -e 's/\btext-tx\b/text-text/g' \
  -e 's/\btext-gold\b/text-brand/g' \
  -e 's/\bbg-gold\b/bg-brand/g' \
  -e 's/\bborder-gold\b/border-brand/g' \
  -e 's/\btext-red\b/text-up/g' \
  -e 's/\btext-green\b/text-positive/g' \
  -e 's/\btext-blue\b/text-down/g' \
  -e 's/\btext-amber\b/text-warning/g' \
  -e 's/\bbg-red\b/bg-up/g' \
  -e 's/\bbg-green\b/bg-positive/g' \
  -e 's/\bbg-blue\b/bg-down/g' \
  -e 's/\bbg-amber\b/bg-warning/g'

cd ..
```

The `\b` word-boundary form keeps prefix/suffix variants intact (`bg-card-hover` matches first; `bg-gold/15` keeps the `/15` opacity suffix because `\b` matches before `/`).

- [ ] **Step 4: Verify no stale references remain**

```bash
cd frontend
rg --vimgrep '\-\-color-(bg|card|elevated|border|tx|gold|red|green|blue|amber|card-hover|border-focus)\b' src/ && echo "STALE VARS REMAIN" || echo "vars clean"
rg --vimgrep '\b(bg|text|border)-(card|card-hover|elevated|border|border-focus|tx|tx-2|tx-3|gold|red|green|blue|amber)\b' src/ && echo "STALE UTILS REMAIN" || echo "utils clean"
cd ..
```

Both lines should print "clean". If anything matches, hand-fix the offending lines using the mapping above and rerun until clean.

Note: `bg-bg` (page background utility) is NOT renamed — `bg` stays as the token name.

- [ ] **Step 5: Typecheck + build**

```bash
cd frontend && npx tsc -b && npm run build
```

Expected: no errors. If any class became invalid (e.g. an old token name we missed), Tailwind v4 will throw "Cannot apply unknown utility class" — fix and re-run.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/app/styles/global.css frontend/src/
git commit -m "feat(ui): migrate to Wise UI design tokens (no aliases)"
```

---

## Task 2: Shared atoms and utils

**Files:**
- Create: `frontend/src/shared/lib/brandInk.ts`
- Create: `frontend/src/shared/ui/Sparkline.tsx`
- Create: `frontend/src/shared/ui/StrategyChip.tsx`
- Create: `frontend/src/shared/ui/EnginePill.tsx`

These are pure presentational helpers used by Tasks 5–11. No data fetching.

- [ ] **Step 1: Create `brandInk.ts`**

```typescript
// frontend/src/shared/lib/brandInk.ts
/**
 * Pick a readable text color for a given brand fill, based on luminance.
 * Adapted from the Wise UI handoff `app.jsx → brandInk()`.
 */
export function brandInk(hex: string): "#0e0f0c" | "#f4f5ef" {
  const m = /^#?([0-9a-f]{6})$/i.exec(hex.trim());
  if (!m) return "#0e0f0c";
  const [r, g, b] = [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16) / 255);
  const lum = 0.2126 * r + 0.7152 * g + 0.0722 * b;
  return lum > 0.55 ? "#0e0f0c" : "#f4f5ef";
}
```

- [ ] **Step 2: Create `Sparkline.tsx`**

```tsx
// frontend/src/shared/ui/Sparkline.tsx
interface SparklineProps {
  values: number[];
  height?: number;
  className?: string;
}

export function Sparkline({ values, height = 92, className }: SparklineProps) {
  if (values.length < 2) {
    return <div className={`flex items-center justify-center text-[11px] text-text-3 ${className ?? ""}`} style={{ height }}>데이터 수집 중</div>;
  }
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const w = 100;
  const points = values.map((v, i) => {
    const x = (i / (values.length - 1)) * w;
    const y = height - ((v - min) / range) * height;
    return `${x},${y}`;
  });
  const linePath = `M${points.join(" L")}`;
  const areaPath = `${linePath} L${w},${height} L0,${height} Z`;
  return (
    <svg viewBox={`0 0 ${w} ${height}`} preserveAspectRatio="none" className={`w-full ${className ?? ""}`} style={{ height }}>
      <path d={areaPath} fill="color-mix(in oklab, var(--color-brand) 18%, transparent)" />
      <path d={linePath} fill="none" stroke="var(--color-brand)" strokeWidth={2.5} strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}
```

- [ ] **Step 3: Create `StrategyChip.tsx`**

```tsx
// frontend/src/shared/ui/StrategyChip.tsx
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";

interface StrategyChipProps {
  strategyType: string;
}

export function StrategyChip({ strategyType }: StrategyChipProps) {
  const color = getStrategyColorValue(strategyType);
  return (
    <span
      className="inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-semibold"
      style={{ backgroundColor: `${color}22`, color }}
    >
      {getStrategyLabel(strategyType)}
    </span>
  );
}
```

- [ ] **Step 4: Create `EnginePill.tsx`**

```tsx
// frontend/src/shared/ui/EnginePill.tsx
interface EnginePillProps {
  label: string;
  active: boolean;
}

export function EnginePill({ label, active }: EnginePillProps) {
  return (
    <span className="inline-flex items-center gap-1.5 px-2.5 py-1 rounded-full bg-surface-2 text-[11px] font-semibold text-text-2">
      <span
        className={`w-1.5 h-1.5 rounded-full ${active ? "bg-positive" : "bg-line-strong"} ${active ? "animate-pulse" : ""}`}
        aria-hidden
      />
      {label}
    </span>
  );
}
```

- [ ] **Step 5: Typecheck**

```bash
cd frontend && npx tsc -b
```

Expected: no errors.

- [ ] **Step 6: Commit**

```bash
git add frontend/src/shared/
git commit -m "feat(ui): add Sparkline/StrategyChip/EnginePill atoms and brandInk util"
```

---

## Task 3: Backend equity-curve endpoint

**Files:**
- Modify: `backend/app/domains/portfolio/schemas.py`
- Modify: `backend/app/domains/portfolio/services.py`
- Modify: `backend/app/domains/portfolio/routers.py`
- Create: `backend/tests/domains/portfolio/test_equity_curve.py`

- [ ] **Step 1: Add `EquityCurvePoint` schema**

In `backend/app/domains/portfolio/schemas.py`, append:

```python
class EquityCurvePoint(CamelModel):
    """30일 자산 곡선 한 지점."""

    date: str  # YYYY-MM-DD (KST 영업일 기준)
    net_asset: int
```

- [ ] **Step 2: Write the failing test**

Create `backend/tests/domains/portfolio/test_equity_curve.py`:

```python
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

import pytest

from app.domains.portfolio.services import PortfolioService


def _make_trade(executed_at, side, total_amount):
    t = AsyncMock()
    t.executed_at = executed_at
    t.side = side
    t.total_amount = total_amount
    t.status = "filled"
    return t


@pytest.mark.asyncio
async def test_equity_curve_empty_trades_returns_flat_curve():
    with patch("app.domains.portfolio.services.PortfolioService._get_current_net_asset",
               new=AsyncMock(return_value=10_000_000)), \
         patch("app.domains.portfolio.services.PortfolioService._get_filled_trades_in_window",
               new=AsyncMock(return_value=[])):
        svc = PortfolioService(db=AsyncMock(), redis_client=AsyncMock())
        result = await svc.get_equity_curve(days=30)
    assert len(result) == 30
    assert all(p.net_asset == 10_000_000 for p in result)


@pytest.mark.asyncio
async def test_equity_curve_subtracts_future_cashflows():
    """Yesterday a buy of 1,000,000 (cashflow -1,000,000) → day-before's net_asset
    should be 1,000,000 higher than today's."""
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    trades = [_make_trade(yesterday + timedelta(hours=10), "buy", 1_000_000)]
    with patch("app.domains.portfolio.services.PortfolioService._get_current_net_asset",
               new=AsyncMock(return_value=10_000_000)), \
         patch("app.domains.portfolio.services.PortfolioService._get_filled_trades_in_window",
               new=AsyncMock(return_value=trades)):
        svc = PortfolioService(db=AsyncMock(), redis_client=AsyncMock())
        result = await svc.get_equity_curve(days=5)
    # last point = today's net_asset
    assert result[-1].net_asset == 10_000_000
    # day before yesterday and earlier reflect the buy not yet happened
    # → net_asset back then = today + 1,000,000 (buy reduced cash by 1M)
    assert result[-3].net_asset == 11_000_000


@pytest.mark.asyncio
async def test_equity_curve_sell_increases_cashflow():
    today = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
    yesterday = today - timedelta(days=1)
    trades = [_make_trade(yesterday + timedelta(hours=10), "sell", 500_000)]
    with patch("app.domains.portfolio.services.PortfolioService._get_current_net_asset",
               new=AsyncMock(return_value=10_000_000)), \
         patch("app.domains.portfolio.services.PortfolioService._get_filled_trades_in_window",
               new=AsyncMock(return_value=trades)):
        svc = PortfolioService(db=AsyncMock(), redis_client=AsyncMock())
        result = await svc.get_equity_curve(days=5)
    # before the sell, net_asset was 500,000 lower
    assert result[-3].net_asset == 9_500_000
```

- [ ] **Step 3: Run the test, expect FAIL**

```bash
cd backend && pytest tests/domains/portfolio/test_equity_curve.py -v
```

Expected: `AttributeError: 'PortfolioService' has no attribute 'get_equity_curve'`.

- [ ] **Step 4: Implement service**

Look at the existing `PortfolioService.get_balance(...)` and `get_today_trades(...)` in `backend/app/domains/portfolio/services.py` to follow the file's conventions. The existing static methods take `redis_client, db` directly. To allow easy patching in tests, refactor minimally — add the new methods as static helpers + a public method:

Append to `PortfolioService`:

```python
@staticmethod
async def _get_current_net_asset(redis_client: aioredis.Redis, db: AsyncSession | None) -> int:
    """현재 net_asset 조회 — 기존 get_balance 응답 재사용."""
    balance = await PortfolioService.get_balance(redis_client, db)
    return int(balance.net_asset)


@staticmethod
async def _get_filled_trades_in_window(db: AsyncSession, since_utc: datetime) -> list:
    """since_utc 이후 체결된 trade 행 반환 (filled 만)."""
    from app.domains.trade.models import Trade
    from sqlalchemy import select

    result = await db.execute(
        select(Trade).where(Trade.status == "filled", Trade.executed_at >= since_utc)
    )
    return list(result.scalars().all())


@staticmethod
async def get_equity_curve(
    redis_client: aioredis.Redis,
    db: AsyncSession,
    days: int = 30,
) -> list[EquityCurvePoint]:
    """trade 테이블 기반 30일 net-asset 시뮬레이션.

    net_asset(day=N-k) = net_asset(today) - Σ_{t > day} cashflow_delta(t)
    cashflow_delta(t) = Σ(sell.total_amount) - Σ(buy.total_amount) on day t.

    KIS 시세 의존 없이 trade 데이터만 사용 (보유 평가금 변동 무시 — Phase 1 단순화).
    """
    from app.common.market.timezone import KST

    now_kst = datetime.now(KST)
    today_kst = now_kst.replace(hour=0, minute=0, second=0, microsecond=0)
    earliest_utc = (today_kst - timedelta(days=days - 1)).astimezone(timezone.utc)

    current_net = await PortfolioService._get_current_net_asset(redis_client, db)
    trades = await PortfolioService._get_filled_trades_in_window(db, earliest_utc) if db else []

    # 일자별 cashflow (KST 기준 날짜로 그룹)
    cashflow: dict[str, int] = {}
    for t in trades:
        if not t.executed_at:
            continue
        kst_dt = t.executed_at.astimezone(KST)
        key = kst_dt.strftime("%Y-%m-%d")
        delta = int(t.total_amount) * (1 if t.side == "sell" else -1)
        cashflow[key] = cashflow.get(key, 0) + delta

    # days개 일자 채우기 (오래된 → 오늘 순서)
    points: list[EquityCurvePoint] = []
    running_future_cashflow = 0
    for i in range(days):
        day = today_kst - timedelta(days=days - 1 - i)
        key = day.strftime("%Y-%m-%d")
        # net_asset at end-of-day(key) = current_net - (cashflow happening AFTER key)
        # iterate from oldest → today: subtract cashflow that happens AFTER 'day'
        # equivalent: accumulate cashflow backward from today
        points.append(EquityCurvePoint(date=key, net_asset=current_net - running_future_cashflow))
        # add today's cashflow to future-running for the NEXT (older) iteration? No:
        # we walk oldest→today; cashflow that happens AFTER current day = cashflow of days after `day`.
        # easier: compute differently — accumulate forward.
        # (placeholder: replaced below)

    # Recompute cleanly: walk today → oldest, subtract that day's cashflow each step backward
    points = []
    asset_at_day_end = current_net
    for k in range(days):
        day = today_kst - timedelta(days=k)
        key = day.strftime("%Y-%m-%d")
        points.append(EquityCurvePoint(date=key, net_asset=int(asset_at_day_end)))
        # moving one day earlier: REMOVE the cashflow that occurred on `day` from current.
        # (because asset BEFORE day's cashflow = asset AFTER - that day's cashflow)
        asset_at_day_end -= cashflow.get(key, 0)

    points.reverse()  # oldest → today
    return points
```

Also import what's needed at the top of `services.py` if missing — `from datetime import datetime, timedelta, timezone` should already be there from existing methods. Verify and add only what's missing.

Also import the new schema at the top of `services.py`:

```python
from app.domains.portfolio.schemas import (
    BalanceResponse,  # existing
    EquityCurvePoint,
    # ... other existing imports
)
```

- [ ] **Step 5: Run the tests, expect PASS**

```bash
cd backend && pytest tests/domains/portfolio/test_equity_curve.py -v
```

Expected: 3 passed.

- [ ] **Step 6: Add router**

Append to `backend/app/domains/portfolio/routers.py`:

```python
from app.domains.portfolio.schemas import EquityCurvePoint  # add to existing import block


@router.get("/equity-curve", response_model=ListResponse[EquityCurvePoint])
async def get_equity_curve(
    days: int = Query(default=30, ge=1, le=365),
    db: AsyncSession = Depends(get_db),
    redis_client: aioredis.Redis = Depends(get_redis),
):
    """30일 자산 곡선 (trade 기반 시뮬레이션)."""
    items = await PortfolioService.get_equity_curve(redis_client, db, days=days)
    return ListResponse(items=items)
```

If `Query` isn't yet imported in that file, add `from fastapi import APIRouter, Depends, Query` (preserve existing imports).

- [ ] **Step 7: Lint + final test sweep**

```bash
cd backend && ruff check app/domains/portfolio/ tests/domains/portfolio/ && pytest tests/domains/portfolio/ -v
```

Expected: ruff clean, all portfolio tests pass.

- [ ] **Step 8: Commit**

```bash
git add backend/app/domains/portfolio/ backend/tests/domains/portfolio/test_equity_curve.py
git commit -m "feat(portfolio): add equity-curve endpoint for 30-day net-asset history"
```

---

## Task 4: Frontend equity-curve API + type

**Files:**
- Modify: `frontend/src/entities/portfolio/api/portfolioApi.ts`
- Modify: `frontend/src/entities/portfolio/model/types.ts`

- [ ] **Step 1: Add type**

In `frontend/src/entities/portfolio/model/types.ts`, append:

```typescript
export interface EquityCurvePoint {
    date: string;       // YYYY-MM-DD
    netAsset: number;
}
```

- [ ] **Step 2: Add API method**

In `frontend/src/entities/portfolio/api/portfolioApi.ts`, update the import line to include `EquityCurvePoint` and add the new method:

```typescript
import type {
    Execution,
    Holding,
    AccountBalance,
    TodayTradesSummary,
    EquityCurvePoint,
} from "../model/types";

export const portfolioApi = {
    getHoldings: () =>
        apiClient.get<ListResponse<Holding>>("/portfolios"),
    getBalance: () =>
        apiClient.get<AccountBalance>("/portfolios/balance"),
    getTodayTrades: () =>
        apiClient.get<TodayTradesSummary>("/portfolios/today-trades"),
    getExecutions: () =>
        apiClient.get<Execution[]>("/portfolios/executions"),
    getEquityCurve: (days = 30) =>
        apiClient.get<ListResponse<EquityCurvePoint>>("/portfolios/equity-curve", { params: { days } }),
};
```

- [ ] **Step 3: Re-export from entity barrel**

Ensure `frontend/src/entities/portfolio/index.ts` re-exports the type. If it already barrels `./model/types`, no change needed. Otherwise add `export type { EquityCurvePoint } from "./model/types";`.

- [ ] **Step 4: Typecheck**

```bash
cd frontend && npx tsc -b
```

Expected: no errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/entities/portfolio/
git commit -m "feat(portfolio): add getEquityCurve client + EquityCurvePoint type"
```

---

## Task 5: Widget — `dashboard-topbar`

**Files:**
- Create: `frontend/src/widgets/dashboard-topbar/DashboardTopbar.tsx`
- Create: `frontend/src/widgets/dashboard-topbar/index.ts`

This widget absorbs the existing `EngineStatus` logic (mode switch, start/stop, engine pills, polling). Read `frontend/src/widgets/engine-status/EngineStatus.tsx` first — copy the React-Query/mutation wiring and rebuild the JSX in the new style.

Visual reference: `/tmp/wise-ui/design_handoff_dashboard_v2/dashboard-v2.jsx → V2Topbar` and the `.v2-topbar*` rules in `styles.css`.

- [ ] **Step 1: Read the existing EngineStatus widget**

```bash
cat frontend/src/widgets/engine-status/EngineStatus.tsx
```

Identify: which hooks/mutations it uses (`dashboardApi.getStatus`, `systemApi.getEngineStatus`/`startEngine`/`stopEngine`/`getTradingMode`/`setTradingMode`, `strategyApi.getList`), and the polling intervals.

- [ ] **Step 2: Create `DashboardTopbar.tsx`**

```tsx
// frontend/src/widgets/dashboard-topbar/DashboardTopbar.tsx
import { useQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { Play, Square } from "lucide-react";
import { dashboardApi } from "@/entities/dashboard";
import { systemApi } from "@/entities/system";
import { EnginePill } from "@/shared/ui/EnginePill";

export function DashboardTopbar() {
  const qc = useQueryClient();
  const { data: status } = useQuery({
    queryKey: ["dashboardStatus"],
    queryFn: () => dashboardApi.getStatus().then((r) => r.data),
    refetchInterval: 10_000,
  });
  const { data: engine } = useQuery({
    queryKey: ["engineStatus"],
    queryFn: () => systemApi.getEngineStatus().then((r) => r.data),
    refetchInterval: 5_000,
  });
  const { data: mode } = useQuery({
    queryKey: ["tradingMode"],
    queryFn: () => systemApi.getTradingMode().then((r) => r.data),
  });

  const setMode = useMutation({
    mutationFn: (m: "mock" | "real") => systemApi.setTradingMode(m),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["tradingMode"] }),
  });
  const startEngine = useMutation({
    mutationFn: () => systemApi.startEngine(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["engineStatus"] }),
  });
  const stopEngine = useMutation({
    mutationFn: () => systemApi.stopEngine(),
    onSuccess: () => qc.invalidateQueries({ queryKey: ["engineStatus"] }),
  });

  const isReal = mode?.mode === "real";
  const collectorActive = !!status?.collectorActive;
  const engineRunning = engine?.status === "running";

  const onClickMode = (target: "mock" | "real") => {
    if (mode?.mode === target) return;
    if (!window.confirm(`${target === "real" ? "실전" : "모의"}투자로 전환할까요?`)) return;
    setMode.mutate(target);
  };

  return (
    <header className="sticky top-0 z-20 bg-surface border-b border-line px-9 py-4.5 flex items-center gap-4">
      <div className="flex items-center gap-4 flex-1 min-w-0">
        <div>
          <h1 className="font-display font-black text-[22px] leading-tight tracking-[-0.02em]">대시보드</h1>
          <p className="text-[11px] text-text-3 mt-0.5">AI 자동매매 현황</p>
        </div>
        <div className="flex items-center gap-2 ml-2">
          <EnginePill label="데이터 수집" active={collectorActive} />
          <EnginePill label="매매 엔진" active={engineRunning} />
        </div>
      </div>

      <div className="flex items-center gap-2">
        <div className="inline-flex items-center bg-surface-2 rounded-[var(--r-pill)] p-[3px]" role="radiogroup" aria-label="투자 모드">
          <button
            role="radio"
            aria-checked={!isReal}
            onClick={() => onClickMode("mock")}
            className={`px-3 py-1 text-[12px] font-semibold rounded-[7px] ${!isReal ? "bg-surface shadow-[0_1px_2px_rgba(14,15,12,0.06)] text-text" : "text-text-3"}`}
          >
            모의투자
          </button>
          <button
            role="radio"
            aria-checked={isReal}
            onClick={() => onClickMode("real")}
            className={`px-3 py-1 text-[12px] font-semibold rounded-[7px] ${isReal ? "bg-negative text-white" : "text-text-3"}`}
          >
            실전투자
          </button>
        </div>
        <button
          onClick={() => startEngine.mutate()}
          disabled={startEngine.isPending || engineRunning}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] bg-brand text-[13px] font-semibold disabled:opacity-50"
          style={{ color: "var(--color-brand-ink)" }}
        >
          <Play size={14} aria-hidden /> 시작
        </button>
        <button
          onClick={() => stopEngine.mutate()}
          disabled={stopEngine.isPending || !engineRunning}
          className="inline-flex items-center gap-1.5 px-3 py-1.5 rounded-[10px] border border-line-strong text-text text-[13px] font-semibold disabled:opacity-50"
        >
          <Square size={14} aria-hidden /> 중지
        </button>
      </div>
    </header>
  );
}
```

If any of the imported entity helpers (`dashboardApi.getStatus` etc.) don't exist with that exact name in your project, open the corresponding `entities/<slice>/api/*.ts` file and use the actual exported method name. Do not invent endpoints — fall back to the names found in `widgets/engine-status/EngineStatus.tsx`.

- [ ] **Step 3: Create barrel**

```typescript
// frontend/src/widgets/dashboard-topbar/index.ts
export { DashboardTopbar } from "./DashboardTopbar";
```

- [ ] **Step 4: Typecheck**

```bash
cd frontend && npx tsc -b
```

Expected: no errors. If `dashboardApi.getStatus`/`systemApi.*` names differ in the codebase, fix imports.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/widgets/dashboard-topbar/
git commit -m "feat(dashboard): add DashboardTopbar widget (absorbs engine-status)"
```

---

## Task 6: Widget — `hero-net-asset`

**Files:**
- Create: `frontend/src/widgets/hero-net-asset/HeroNetAsset.tsx`
- Create: `frontend/src/widgets/hero-net-asset/index.ts`

Visual reference: `dashboard-v2.jsx → V2Hero`, `.v2-hero*` rules in `styles.css`.

- [ ] **Step 1: Create `HeroNetAsset.tsx`**

```tsx
// frontend/src/widgets/hero-net-asset/HeroNetAsset.tsx
import { useQuery } from "@tanstack/react-query";
import { TrendingUp } from "lucide-react";
import { portfolioApi } from "@/entities/portfolio";
import { Sparkline } from "@/shared/ui/Sparkline";
import { Spinner } from "@/shared/ui/Spinner";
import { formatKrw, formatPercent, formatSignedKrwWithRate } from "@/shared/lib/format-number";
import dayjs from "dayjs";

export function HeroNetAsset() {
  const { data: balance, isLoading } = useQuery({
    queryKey: ["balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });
  const { data: curve } = useQuery({
    queryKey: ["equityCurve", 30],
    queryFn: () => portfolioApi.getEquityCurve(30).then((r) => r.data),
    refetchInterval: 60_000,
  });

  if (isLoading || !balance) {
    return (
      <div className="ui-card p-7 flex items-center justify-center" style={{ minHeight: 220 }}>
        <Spinner />
      </div>
    );
  }

  const positive = balance.totalProfitLoss >= 0;
  const deltaBg = positive ? "rgba(208,50,56,.12)" : "rgba(56,200,255,.14)";
  const deltaFg = positive ? "var(--color-up)" : "var(--color-down)";
  const cashRatio = balance.totalEvalAmount > 0 ? balance.deposit / balance.totalEvalAmount : 0;
  const values = (curve?.items ?? []).map((p) => p.netAsset);

  return (
    <section className="ui-card p-7">
      <div className="flex items-center justify-between">
        <span className="text-[12px] font-semibold uppercase tracking-[0.04em] text-text-3">총 자산</span>
        <span className="text-[11px] text-text-3 num">{dayjs().format("YYYY-MM-DD HH:mm")} KST</span>
      </div>
      <div className="font-display font-black mt-3 num" style={{ fontSize: 56, lineHeight: 1.05, letterSpacing: "-0.025em" }}>
        {formatKrw(balance.netAsset)}
      </div>
      <div className="flex items-center gap-2 mt-2">
        <span
          className="inline-flex items-center gap-1 px-2.5 py-1 rounded-full text-[13px] font-bold"
          style={{ backgroundColor: deltaBg, color: deltaFg }}
        >
          <TrendingUp size={14} aria-hidden />
          {formatSignedKrwWithRate(balance.totalProfitLoss, balance.totalProfitRate)}
        </span>
        <span className="text-[11px] text-text-3">30일</span>
      </div>
      <div className="mt-4">
        <Sparkline values={values} height={92} />
      </div>
      <div className="grid grid-cols-3 gap-4 mt-3.5 pt-3.5 border-t border-line">
        <div>
          <p className="text-[11px] text-text-3">평가 금액</p>
          <p className="num text-[16px] font-bold">{formatKrw(balance.totalEvalAmount)}</p>
        </div>
        <div>
          <p className="text-[11px] text-text-3">예수금</p>
          <p className="num text-[16px] font-bold">{formatKrw(balance.deposit)}</p>
        </div>
        <div>
          <p className="text-[11px] text-text-3">현금 비중</p>
          <p className="num text-[16px] font-bold">{formatPercent(cashRatio * 100)}</p>
        </div>
      </div>
    </section>
  );
}
```

- [ ] **Step 2: Barrel**

```typescript
// frontend/src/widgets/hero-net-asset/index.ts
export { HeroNetAsset } from "./HeroNetAsset";
```

- [ ] **Step 3: Typecheck**

```bash
cd frontend && npx tsc -b
```

Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/widgets/hero-net-asset/
git commit -m "feat(dashboard): add HeroNetAsset widget with 30-day sparkline"
```

---

## Task 7: Widget — `today-bento`

**Files:**
- Create: `frontend/src/widgets/today-bento/TodayBento.tsx`
- Create: `frontend/src/widgets/today-bento/index.ts`

Visual reference: `dashboard-v2.jsx → V2BentoRight`.

- [ ] **Step 1: Create `TodayBento.tsx`**

```tsx
// frontend/src/widgets/today-bento/TodayBento.tsx
import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio";
import { Spinner } from "@/shared/ui/Spinner";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";

function Tile({ label, value, sub, emphasised }: { label: string; value: string; sub?: string; emphasised?: boolean }) {
  if (emphasised) {
    return (
      <div className="rounded-[var(--r-card)] p-4.5" style={{ background: "var(--color-brand)", color: "var(--color-brand-ink)" }}>
        <p className="text-[11px] font-semibold uppercase tracking-[0.04em]" style={{ color: "color-mix(in oklab, var(--color-brand-ink) 60%, transparent)" }}>{label}</p>
        <p className="font-display num mt-1" style={{ fontSize: 20, fontWeight: 800, letterSpacing: "-0.015em" }}>{value}</p>
        {sub && <p className="text-[11px] mt-0.5" style={{ color: "color-mix(in oklab, var(--color-brand-ink) 70%, transparent)" }}>{sub}</p>}
      </div>
    );
  }
  return (
    <div className="rounded-[var(--r-card)] bg-surface-2 p-4.5">
      <p className="text-[11px] font-semibold uppercase tracking-[0.04em] text-text-3">{label}</p>
      <p className="font-display num mt-1 text-text" style={{ fontSize: 20, fontWeight: 800, letterSpacing: "-0.015em" }}>{value}</p>
      {sub && <p className="text-[11px] text-text-3 mt-0.5">{sub}</p>}
    </div>
  );
}

export function TodayBento() {
  const { data, isLoading } = useQuery({
    queryKey: ["todayTrades"],
    queryFn: () => portfolioApi.getTodayTrades().then((r) => r.data),
    refetchInterval: 30_000,
  });
  if (isLoading || !data) {
    return <div className="ui-card flex items-center justify-center" style={{ minHeight: 220 }}><Spinner /></div>;
  }
  const sign = data.realizedProfit >= 0 ? "+" : "";
  return (
    <div className="grid grid-cols-2 gap-2.5">
      <Tile
        label="오늘 손익"
        value={`${sign}${formatKrw(data.realizedProfit)}`}
        sub={`${sign}${formatPercent(data.realizedProfitRate)}`}
        emphasised
      />
      <Tile
        label="거래 건수"
        value={`${data.totalCount}건`}
        sub={`매수 ${data.buyCount} · 매도 ${data.sellCount}`}
      />
      <Tile label="매수금" value={formatKrw(data.buyAmount)} />
      <Tile label="매도금" value={formatKrw(data.sellAmount)} />
    </div>
  );
}
```

- [ ] **Step 2: Barrel + typecheck + commit**

```typescript
// frontend/src/widgets/today-bento/index.ts
export { TodayBento } from "./TodayBento";
```

```bash
cd frontend && npx tsc -b
git add frontend/src/widgets/today-bento/
git commit -m "feat(dashboard): add TodayBento 4-tile widget"
```

---

## Task 8: Widget — `strategy-rope`

**Files:**
- Create: `frontend/src/widgets/strategy-rope/StrategyRope.tsx`
- Create: `frontend/src/widgets/strategy-rope/index.ts`

Visual reference: `dashboard-v2.jsx → V2StrategyRope`.

- [ ] **Step 1: Create `StrategyRope.tsx`**

```tsx
// frontend/src/widgets/strategy-rope/StrategyRope.tsx
import { useQuery } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy";
import { Spinner } from "@/shared/ui/Spinner";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";

export function StrategyRope() {
  const { data, isLoading } = useQuery({
    queryKey: ["strategies"],
    queryFn: () => strategyApi.getList().then((r) => r.data),
  });
  if (isLoading || !data) {
    return <div className="ui-card p-4 flex justify-center"><Spinner /></div>;
  }
  const active = (data.items ?? []).filter((s: { isActive: boolean }) => s.isActive);
  const total = active.reduce((sum, s: { capitalAllocationPct?: number }) => sum + (s.capitalAllocationPct ?? 0), 0) || 1;

  return (
    <section className="ui-card px-6 py-4.5">
      <div className="flex items-center justify-between mb-3">
        <h2 className="text-[13px] font-bold text-text">활성 전략 배분</h2>
        <span className="text-[12px] text-text-3">총 100%</span>
      </div>
      <div className="flex gap-[3px] h-11 rounded-[var(--r-card)] overflow-hidden">
        {active.map((s: { strategyType: string; capitalAllocationPct?: number }) => {
          const pct = ((s.capitalAllocationPct ?? 0) / total) * 100;
          return (
            <div
              key={s.strategyType}
              className="flex items-center justify-between px-4 text-white text-[12px] font-bold"
              style={{ flex: pct, backgroundColor: getStrategyColorValue(s.strategyType) }}
            >
              <span className="truncate">{getStrategyLabel(s.strategyType)}</span>
              <span
                className="inline-flex items-center px-2 py-0.5 rounded-full text-[11px]"
                style={{ backgroundColor: "rgba(255,255,255,0.18)" }}
              >
                {pct.toFixed(0)}%
              </span>
            </div>
          );
        })}
      </div>
    </section>
  );
}
```

If `strategyApi.getList()`'s item shape differs (field names like `is_active` vs `isActive`, `capital_allocation_pct` vs `capitalAllocationPct`), adapt the property accesses to the actual TypeScript type — open `frontend/src/entities/strategy/model/types.ts` to confirm.

- [ ] **Step 2: Barrel + typecheck + commit**

```typescript
// frontend/src/widgets/strategy-rope/index.ts
export { StrategyRope } from "./StrategyRope";
```

```bash
cd frontend && npx tsc -b
git add frontend/src/widgets/strategy-rope/
git commit -m "feat(dashboard): add StrategyRope allocation widget"
```

---

## Task 9: Widget — `today-by-stock`

**Files:**
- Create: `frontend/src/widgets/today-by-stock/TodayByStock.tsx`
- Create: `frontend/src/widgets/today-by-stock/index.ts`

Visual reference: `dashboard-v2.jsx → V2TodayByStock`.

- [ ] **Step 1: Create `TodayByStock.tsx`**

```tsx
// frontend/src/widgets/today-by-stock/TodayByStock.tsx
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { tradeApi } from "@/entities/trade";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyChip } from "@/shared/ui/StrategyChip";
import { formatKrw, formatPercent, formatSignedKrwWithRate } from "@/shared/lib/format-number";

export function TodayByStock() {
  const navigate = useNavigate();
  const { data, isLoading } = useQuery({
    queryKey: ["tradeStatsByStock", "today"],
    queryFn: () => tradeApi.getStatsByStock({ period: "today" }).then((r) => r.data),
    refetchInterval: 30_000,
  });

  return (
    <section className="ui-card">
      <header className="flex items-center justify-between px-5 pt-4.5 pb-3">
        <h2 className="text-[14px] font-bold text-text">오늘 종목별 손익</h2>
        <span className="text-[11px] text-text-3">{data?.items?.length ?? 0}건</span>
      </header>
      {isLoading ? (
        <div className="p-6 flex justify-center"><Spinner /></div>
      ) : !data?.items?.length ? (
        <EmptyState message="오늘 거래가 없습니다" />
      ) : (
        <ul>
          {data.items.map((s) => {
            const positive = s.totalProfit >= 0;
            return (
              <li
                key={s.stockCode}
                onClick={() => navigate(`/stocks/${s.stockCode}`)}
                className="grid grid-cols-[1fr_auto_auto] gap-3 px-5 py-3 border-t border-line cursor-pointer hover:bg-chip"
              >
                <div>
                  <p className="text-[14px] font-bold text-text">{s.stockName}</p>
                  <p className="text-[11px] text-text-3 num">{s.stockCode}</p>
                </div>
                <div className="flex items-center gap-2">
                  {s.strategyType && <StrategyChip strategyType={s.strategyType} />}
                  <span className="text-[11px] text-text-3 num">{s.totalTrades}건</span>
                </div>
                <div className={positive ? "text-up text-right" : "text-down text-right"}>
                  <p className="text-[14px] font-extrabold num">{formatPercent(s.profitRate)}</p>
                  <p className="text-[11px] num opacity-80">{formatSignedKrwWithRate(s.totalProfit, s.profitRate).split(" ")[0]}</p>
                </div>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
```

Open `frontend/src/entities/trade/model/types.ts` to confirm the exact field names returned by `getStatsByStock`. Adjust property accesses if a name differs (e.g. `totalProfit` vs `realizedProfit`).

- [ ] **Step 2: Barrel + typecheck + commit**

```typescript
// frontend/src/widgets/today-by-stock/index.ts
export { TodayByStock } from "./TodayByStock";
```

```bash
cd frontend && npx tsc -b
git add frontend/src/widgets/today-by-stock/
git commit -m "feat(dashboard): add TodayByStock list widget"
```

---

## Task 10: Widget — `holdings-heatmap`

**Files:**
- Create: `frontend/src/widgets/holdings-heatmap/HoldingsHeatmap.tsx`
- Create: `frontend/src/widgets/holdings-heatmap/index.ts`

Visual reference: `dashboard-v2.jsx → V2Holdings` and `.v3-hmap*` rules in `styles.css`.

- [ ] **Step 1: Create `HoldingsHeatmap.tsx`**

```tsx
// frontend/src/widgets/holdings-heatmap/HoldingsHeatmap.tsx
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { portfolioApi } from "@/entities/portfolio";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";

function tileColor(profitRate: number): string {
  const intensity = Math.min(1, Math.abs(profitRate) / 16);
  const alpha = 0.10 + intensity * 0.55;
  if (profitRate >= 0) return `rgba(208, 50, 56, ${alpha})`;  // up = red
  return `rgba(56, 200, 255, ${alpha})`;                      // down = blue/cyan
}

export function HoldingsHeatmap() {
  const navigate = useNavigate();
  const { data, isLoading } = useQuery({
    queryKey: ["balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });
  const items = data?.items ?? [];
  const totalCost = items.reduce((s, h) => s + h.averagePrice * h.quantity, 0) || 1;

  return (
    <section className="ui-card">
      <header className="flex items-center justify-between px-5 pt-4.5 pb-2">
        <h2 className="text-[14px] font-bold text-text">보유 종목</h2>
        <span className="text-[11px] text-text-3">박스 크기 = 평가금액 · {items.length}개</span>
      </header>
      {isLoading ? (
        <div className="p-6 flex justify-center"><Spinner /></div>
      ) : !items.length ? (
        <EmptyState message="보유 종목이 없습니다" />
      ) : (
        <div className="flex flex-wrap gap-1.5 p-3" style={{ minHeight: 230 }}>
          {items.map((h) => {
            const positive = h.profitRate >= 0;
            const weight = (h.averagePrice * h.quantity) / totalCost;
            return (
              <button
                key={h.stockCode}
                onClick={() => navigate(`/stocks/${h.stockCode}`)}
                className="flex flex-col text-left border border-line rounded-2xl p-3.5 transition-[filter] hover:[filter:brightness(1.05)]"
                style={{
                  flexGrow: weight * 100,
                  minWidth: 120,
                  minHeight: 110,
                  backgroundColor: tileColor(h.profitRate),
                }}
              >
                <span className="text-[14px] font-bold text-text">{h.stockName}</span>
                <span className={`font-display num mt-auto ${positive ? "text-up" : "text-down"}`} style={{ fontSize: 22, fontWeight: 900 }}>
                  {formatPercent(h.profitRate)}
                </span>
                <span className="text-[11px] text-text-3 num">{formatKrw(h.evalAmount)}</span>
              </button>
            );
          })}
        </div>
      )}
    </section>
  );
}
```

- [ ] **Step 2: Barrel + typecheck + commit**

```typescript
// frontend/src/widgets/holdings-heatmap/index.ts
export { HoldingsHeatmap } from "./HoldingsHeatmap";
```

```bash
cd frontend && npx tsc -b
git add frontend/src/widgets/holdings-heatmap/
git commit -m "feat(dashboard): add HoldingsHeatmap widget"
```

---

## Task 11: Widget — `execution-timeline`

**Files:**
- Create: `frontend/src/widgets/execution-timeline/ExecutionTimeline.tsx`
- Create: `frontend/src/widgets/execution-timeline/index.ts`

Visual reference: `dashboard-v2.jsx → V2ExecutionTimeline`. Reuses the existing KIS+DB union logic — open `frontend/src/widgets/trade-table/TradeTable.tsx` to see how it merges `portfolioApi.getExecutions()` (KIS) with `tradeApi.getList({ from: today, to: today })` (DB). Copy the merge logic into this widget; do not modify the existing `TradeTable` (still used by `pages/trade-history`).

- [ ] **Step 1: Create `ExecutionTimeline.tsx`**

```tsx
// frontend/src/widgets/execution-timeline/ExecutionTimeline.tsx
import { useQuery } from "@tanstack/react-query";
import { useNavigate } from "react-router-dom";
import { portfolioApi } from "@/entities/portfolio";
import { tradeApi } from "@/entities/trade";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyChip } from "@/shared/ui/StrategyChip";
import { formatKrw, formatQuantity } from "@/shared/lib/format-number";
import dayjs from "dayjs";

interface Row {
  key: string;
  time: string;
  stockCode: string;
  stockName: string;
  side: "buy" | "sell";
  quantity: number;
  price: number;
  totalAmount: number;
  strategyType: string | null;
  tradeReason: string | null;
}

function mergeRows(kis: Array<{ orderNo: string; stockCode: string; stockName: string; side: string; quantity: number; price: number; totalAmount: number; executedAt: string; strategyType: string | null; tradeReason: string | null }> | undefined,
                   db: Array<{ id: string; stockCode: string; stockName: string; side: string; quantity: number; price: number; totalAmount: number; executedAt: string | null; createdAt: string; strategyType: string | null; tradeReason: string | null; status: string }> | undefined): Row[] {
  const rows: Row[] = [];
  for (const e of kis ?? []) {
    rows.push({
      key: `k:${e.orderNo}`,
      time: e.executedAt,
      stockCode: e.stockCode,
      stockName: e.stockName,
      side: (e.side === "buy" ? "buy" : "sell"),
      quantity: e.quantity,
      price: e.price,
      totalAmount: e.totalAmount,
      strategyType: e.strategyType,
      tradeReason: e.tradeReason,
    });
  }
  for (const t of db ?? []) {
    if (t.status !== "filled") continue;
    rows.push({
      key: `d:${t.id}`,
      time: t.executedAt ?? t.createdAt,
      stockCode: t.stockCode,
      stockName: t.stockName,
      side: (t.side === "buy" ? "buy" : "sell"),
      quantity: t.quantity,
      price: t.price,
      totalAmount: t.totalAmount,
      strategyType: t.strategyType,
      tradeReason: t.tradeReason,
    });
  }
  // dedupe by stockCode+time+side (KIS+DB可 overlap)
  const seen = new Set<string>();
  const dedup: Row[] = [];
  for (const r of rows.sort((a, b) => dayjs(b.time).valueOf() - dayjs(a.time).valueOf())) {
    const sig = `${r.stockCode}|${r.side}|${dayjs(r.time).format("HH:mm:ss")}`;
    if (seen.has(sig)) continue;
    seen.add(sig);
    dedup.push(r);
  }
  return dedup;
}

export function ExecutionTimeline() {
  const navigate = useNavigate();
  const today = dayjs().format("YYYY-MM-DD");
  const { data: kis, isLoading: l1 } = useQuery({
    queryKey: ["kisExecutions"],
    queryFn: () => portfolioApi.getExecutions().then((r) => r.data),
    refetchInterval: 15_000,
  });
  const { data: dbList, isLoading: l2 } = useQuery({
    queryKey: ["tradesToday"],
    queryFn: () => tradeApi.getList({ from: today, to: today, perPage: 200 }).then((r) => r.data),
    refetchInterval: 15_000,
  });
  const rows = mergeRows(kis, dbList?.items);

  return (
    <section className="ui-card">
      <header className="flex items-center justify-between px-5 pt-4.5 pb-3">
        <h2 className="text-[14px] font-bold text-text">체결 내역</h2>
        <span className="text-[11px] text-text-3">오늘 · {rows.length}건</span>
      </header>
      {l1 || l2 ? (
        <div className="p-6 flex justify-center"><Spinner /></div>
      ) : !rows.length ? (
        <EmptyState message="오늘 체결 내역이 없습니다" />
      ) : (
        <ol>
          {rows.map((r) => (
            <li
              key={r.key}
              onClick={() => navigate(`/stocks/${r.stockCode}`)}
              className="grid grid-cols-[110px_1fr_auto] gap-4.5 px-5 py-3 border-t border-line cursor-pointer hover:bg-chip"
            >
              <div className="flex items-center gap-2">
                <span className="text-[12px] text-text-3 num">{dayjs(r.time).format("HH:mm:ss")}</span>
                <span
                  className="text-[11px] font-bold px-1.5 py-0.5 rounded"
                  style={{
                    color: r.side === "buy" ? "var(--color-up)" : "var(--color-down)",
                    backgroundColor: r.side === "buy" ? "rgba(208,50,56,.12)" : "rgba(56,200,255,.14)",
                  }}
                >
                  {r.side === "buy" ? "매수" : "매도"}
                </span>
              </div>
              <div>
                <div className="flex items-center gap-2">
                  <span className="text-[14px] font-bold text-text">{r.stockName}</span>
                  <span className="text-[11px] text-text-3 num">{r.stockCode}</span>
                  {r.strategyType && <StrategyChip strategyType={r.strategyType} />}
                </div>
                {r.tradeReason && <p className="text-[11px] text-text-3 mt-0.5">{r.tradeReason}</p>}
              </div>
              <div className="text-right">
                <p className="text-[11px] text-text-3 num">{formatQuantity(r.quantity)} × {formatKrw(r.price)}</p>
                <p className="text-[14px] font-bold num">{formatKrw(r.totalAmount)}</p>
              </div>
            </li>
          ))}
        </ol>
      )}
    </section>
  );
}
```

- [ ] **Step 2: Barrel + typecheck + commit**

```typescript
// frontend/src/widgets/execution-timeline/index.ts
export { ExecutionTimeline } from "./ExecutionTimeline";
```

```bash
cd frontend && npx tsc -b
git add frontend/src/widgets/execution-timeline/
git commit -m "feat(dashboard): add ExecutionTimeline widget"
```

---

## Task 12: Wire `DashboardPage` and delete obsolete widgets

**Files:**
- Modify: `frontend/src/pages/dashboard/DashboardPage.tsx`
- Delete: `frontend/src/widgets/portfolio-summary/`
- Delete: `frontend/src/widgets/performance-summary/`
- Delete: `frontend/src/widgets/today-summary/`
- Delete: `frontend/src/widgets/holdings-summary/`
- Delete (conditional): `frontend/src/widgets/engine-status/`

- [ ] **Step 1: Replace `DashboardPage.tsx`**

Overwrite the file with:

```tsx
// frontend/src/pages/dashboard/DashboardPage.tsx
import { DashboardTopbar } from "@/widgets/dashboard-topbar";
import { HeroNetAsset } from "@/widgets/hero-net-asset";
import { TodayBento } from "@/widgets/today-bento";
import { StrategyRope } from "@/widgets/strategy-rope";
import { TodayByStock } from "@/widgets/today-by-stock";
import { HoldingsHeatmap } from "@/widgets/holdings-heatmap";
import { ExecutionTimeline } from "@/widgets/execution-timeline";

export function Component() {
  return (
    <div className="flex flex-col min-h-screen bg-bg">
      <DashboardTopbar />
      <main className="px-6 md:px-9 pt-6 pb-16 space-y-4">
        <div className="grid grid-cols-1 lg:grid-cols-[1.65fr_1fr] gap-4">
          <HeroNetAsset />
          <TodayBento />
        </div>
        <StrategyRope />
        <div className="grid grid-cols-1 lg:grid-cols-[1.25fr_1fr] gap-4">
          <TodayByStock />
          <HoldingsHeatmap />
        </div>
        <ExecutionTimeline />
      </main>
    </div>
  );
}
```

- [ ] **Step 2: Delete obsolete widgets**

```bash
rm -rf frontend/src/widgets/portfolio-summary frontend/src/widgets/performance-summary frontend/src/widgets/today-summary frontend/src/widgets/holdings-summary
```

- [ ] **Step 3: Check for remaining `engine-status` imports**

```bash
grep -rln "@/widgets/engine-status\|widgets/engine-status" frontend/src/ | grep -v "engine-status/"
```

If the result is empty, delete it too:

```bash
rm -rf frontend/src/widgets/engine-status
```

If it lists other consumers, leave the directory in place.

- [ ] **Step 4: Typecheck + build**

```bash
cd frontend && npx tsc -b && npm run build
```

Expected: no errors.

- [ ] **Step 5: Commit**

```bash
git add frontend/src/pages/dashboard/DashboardPage.tsx frontend/src/widgets/
git commit -m "feat(dashboard): wire new widget tree and remove obsolete summaries"
```

---

## Task 13: Final integration and smoke

**Files:** none (verification only)

- [ ] **Step 1: Full backend test sweep**

```bash
cd backend && pytest tests/domains/portfolio/ -q
```

Expected: all green.

- [ ] **Step 2: Frontend typecheck + build + lint**

```bash
cd frontend && npx tsc -b && npm run lint && npm run build
```

Expected: no errors.

- [ ] **Step 3: Stale-token sweep**

```bash
cd frontend
rg --vimgrep '\-\-color-(bg|card|elevated|border|tx|gold|red|green|blue|amber|card-hover|border-focus)\b' src/ || echo "vars clean"
rg --vimgrep '\b(bg|text|border)-(card|card-hover|elevated|border|border-focus|tx|tx-2|tx-3|gold|red|green|blue|amber)\b' src/ || echo "utils clean"
```

Both should print "clean".

- [ ] **Step 4: Manual visual sweep**

Start the dev server (`cd frontend && npm run dev`) or open the deployed environment after redeploy. Inspect:

- Dashboard — Topbar (모드 스위치 / 시작·중지 / 엔진 pill), Hero (56px 자산 + delta chip + 스파크라인 + footer), Bento (4 타일, 첫 타일 brand 색), StrategyRope (활성 전략 비례 막대), TodayByStock (종목 리스트 + 손익 색), HoldingsHeatmap (히트맵 색·크기), ExecutionTimeline (시간순 체결).
- 종목 상세 (`/stocks/{code}`) — 토큰 마이그레이션이 깨뜨리지 않았는지 확인.
- 거래 이력 (`/trades`) — `TradeTable`이 새 토큰으로 렌더.
- 전략, 스크리너, 시스템 페이지 — 색·border·hover 모두 정상.

- [ ] **Step 5: Final commit (if any tweaks)**

```bash
git status
# if anything changed during smoke:
git add -A && git commit -m "chore(dashboard): finalize Wise UI integration"
```

---

## Self-Review

- **Spec coverage:**
  - 토큰 마이그레이션 → Task 1.
  - Atoms / brandInk → Task 2.
  - equity-curve 백엔드 → Task 3.
  - getEquityCurve 프론트 API → Task 4.
  - 7 신규 위젯 → Tasks 5–11.
  - DashboardPage 재구성 + 구 위젯 삭제 → Task 12.
  - 검증 / 회귀 / 비주얼 → Task 13.
  - Out of scope (라이트 테마, 사용자 설정 UI 등) — 본 plan에 작업 없음 (의도된 누락).
- **Placeholder scan:** 각 Task에 완전한 코드/명령. 변수 명·타입 명·엔드포인트 경로 모두 명시. KIS·trade `getStatsByStock` 등 일부 타입은 "프로젝트 실제 필드 확인 후 매핑"으로 표시 — 이는 placeholder가 아닌 codebase-검증 지시.
- **Type consistency:** `EquityCurvePoint`(date: str, net_asset: int / camelCase netAsset), `portfolioApi.getEquityCurve(days)`, `ListResponse<EquityCurvePoint>`, `Sparkline values: number[]` — Task 3/4/6에서 일관.
- **Codemod 누락 리스크**: Task 1 Step 4의 grep 검증으로 보장.
