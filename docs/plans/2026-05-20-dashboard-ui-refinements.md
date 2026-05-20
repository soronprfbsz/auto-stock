# Dashboard UI Refinements Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development.

**Goal:** Apply 6 dashboard UX refinements: infinite-scroll executions, aligned topbar/sidebar header heights, lucide-react menu icons, collapsible sidebar, branded logo header, and a recharts-based Hero sparkline.

**Architecture:** Mostly small, file-scoped frontend changes. One new Zustand store and one new hook. No backend.

**Tech Stack:** React + TypeScript, Tailwind v4, Zustand, TanStack Query (`useInfiniteQuery`), recharts, lucide-react.

Spec: `docs/specs/2026-05-20-dashboard-ui-refinements-design.md`

---

## File Structure

- Create: `frontend/src/shared/store/sidebarStore.ts`
- Create: `frontend/src/shared/lib/useInfiniteScroll.ts`
- Modify: `frontend/src/shared/ui/Sparkline.tsx`
- Modify: `frontend/src/widgets/sidebar/Sidebar.tsx`
- Modify: `frontend/src/widgets/dashboard-topbar/DashboardTopbar.tsx`
- Modify: `frontend/src/widgets/execution-timeline/ExecutionTimeline.tsx`
- Modify: `frontend/src/app/App.tsx`

---

## Task 1: Sparkline → recharts AreaChart

**Files:** Modify `frontend/src/shared/ui/Sparkline.tsx`

- [ ] **Step 1: Replace `Sparkline.tsx` body** (keep the existing interface).

```tsx
// frontend/src/shared/ui/Sparkline.tsx
import { useId } from "react";
import { Area, AreaChart, ResponsiveContainer, XAxis, YAxis } from "recharts";

interface SparklineProps {
  values: number[];
  height?: number;
  className?: string;
}

export function Sparkline({ values, height = 92, className }: SparklineProps) {
  const gradientId = useId();
  if (values.length < 2) {
    return (
      <div
        className={`flex items-center justify-center text-[11px] text-text-3 ${className ?? ""}`}
        style={{ height }}
      >
        데이터 수집 중
      </div>
    );
  }
  const data = values.map((v, i) => ({ i, v }));
  return (
    <div className={`w-full ${className ?? ""}`} style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <AreaChart data={data} margin={{ top: 2, right: 0, bottom: 0, left: 0 }}>
          <defs>
            <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
              <stop offset="0%" stopColor="var(--color-brand)" stopOpacity={0.3} />
              <stop offset="100%" stopColor="var(--color-brand)" stopOpacity={0} />
            </linearGradient>
          </defs>
          <XAxis hide dataKey="i" />
          <YAxis hide domain={["auto", "auto"]} />
          <Area
            type="monotone"
            dataKey="v"
            stroke="var(--color-brand)"
            strokeWidth={2.5}
            fill={`url(#${gradientId})`}
            dot={false}
            isAnimationActive={false}
          />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
```

- [ ] **Step 2: Typecheck**

```bash
cd frontend && npx tsc -b
```

Expected: no errors.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/shared/ui/Sparkline.tsx
git commit -m "feat(ui): re-implement Sparkline with recharts AreaChart"
```

---

## Task 2: `useInfiniteScroll` hook

**Files:** Create `frontend/src/shared/lib/useInfiniteScroll.ts`

- [ ] **Step 1: Implement the hook**

```typescript
// frontend/src/shared/lib/useInfiniteScroll.ts
import { useEffect, useRef } from "react";

interface Options {
  enabled: boolean;
  onIntersect: () => void;
  rootMargin?: string;
}

/**
 * Attach the returned ref to a sentinel element near the bottom of a list.
 * When it intersects the viewport (and `enabled` is true), `onIntersect` fires.
 */
export function useInfiniteScroll<T extends Element>({
  enabled,
  onIntersect,
  rootMargin = "200px",
}: Options) {
  const ref = useRef<T | null>(null);

  useEffect(() => {
    const node = ref.current;
    if (!node || !enabled) return;
    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting) onIntersect();
      },
      { rootMargin },
    );
    observer.observe(node);
    return () => observer.disconnect();
  }, [enabled, onIntersect, rootMargin]);

  return ref;
}
```

- [ ] **Step 2: Typecheck + commit**

```bash
cd frontend && npx tsc -b
cd ..
git add frontend/src/shared/lib/useInfiniteScroll.ts
git commit -m "feat(ui): add useInfiniteScroll hook (IntersectionObserver)"
```

---

## Task 3: Sidebar Zustand store

**Files:** Create `frontend/src/shared/store/sidebarStore.ts`

- [ ] **Step 1: Implement the store**

```typescript
// frontend/src/shared/store/sidebarStore.ts
import { create } from "zustand";
import { persist } from "zustand/middleware";

interface SidebarState {
  collapsed: boolean;
  toggle: () => void;
  setCollapsed: (v: boolean) => void;
}

export const useSidebarStore = create<SidebarState>()(
  persist(
    (set) => ({
      collapsed: false,
      toggle: () => set((s) => ({ collapsed: !s.collapsed })),
      setCollapsed: (v) => set({ collapsed: v }),
    }),
    { name: "sidebar-collapsed" },
  ),
);
```

If `zustand/middleware` `persist` import path differs in this project's installed version, adapt — verify with `cat frontend/node_modules/zustand/package.json | head -20` or check existing stores in `frontend/src/shared/store/` for the import pattern.

- [ ] **Step 2: Typecheck + commit**

```bash
cd frontend && npx tsc -b
cd ..
git add frontend/src/shared/store/sidebarStore.ts
git commit -m "feat(ui): add sidebar collapsed Zustand store"
```

---

## Task 4: Sidebar redesign (icons + collapse + logo)

**Files:** Modify `frontend/src/widgets/sidebar/Sidebar.tsx`

- [ ] **Step 1: Read current file first**

```bash
cat frontend/src/widgets/sidebar/Sidebar.tsx
```

Identify the current structure (desktop xl+, tablet md~xl, mobile <md sections).

- [ ] **Step 2: Replace the file with this new version**

```tsx
// frontend/src/widgets/sidebar/Sidebar.tsx
import { NavLink } from "react-router-dom";
import {
  BarChart3,
  Briefcase,
  ChevronLeft,
  ChevronRight,
  LayoutGrid,
  ListOrdered,
  Search,
  Settings,
} from "lucide-react";
import { useSidebarStore } from "@/shared/store/sidebarStore";

const nav = [
  { to: "/", label: "대시보드", Icon: LayoutGrid, end: true },
  { to: "/holdings", label: "보유 종목", Icon: Briefcase },
  { to: "/trades", label: "매매 이력", Icon: ListOrdered },
  { to: "/analysis", label: "분석", Icon: BarChart3 },
  { to: "/strategy", label: "전략 설정", Icon: Settings },
  { to: "/stocks", label: "종목 검색", Icon: Search },
];

export function Sidebar() {
  const collapsed = useSidebarStore((s) => s.collapsed);
  const toggle = useSidebarStore((s) => s.toggle);

  return (
    <>
      {/* Desktop / tablet sidebar (md+) */}
      <aside
        className="hidden md:flex fixed inset-y-0 left-0 bg-surface border-r border-line flex-col z-40 transition-[width] duration-150"
        style={{ width: collapsed ? 48 : 208 }}
      >
        {/* Header — logo badge + product name */}
        <div className="h-16 border-b border-line flex items-center px-3 gap-2.5">
          <div
            className="w-8 h-8 rounded-full bg-brand flex items-center justify-center text-[14px] font-bold shrink-0"
            style={{ color: "var(--color-brand-ink)" }}
            aria-label="Auto Stock 로고"
          >
            A
          </div>
          {!collapsed && (
            <div className="min-w-0">
              <p className="text-sm font-bold tracking-tight truncate">Auto Stock</p>
              <p className="text-[11px] text-text-3 truncate">AI 자동매매 시스템</p>
            </div>
          )}
        </div>

        {/* Menu */}
        <nav className="flex-1 py-3 px-1.5 space-y-0.5">
          {nav.map(({ to, label, Icon, end }) => (
            <NavLink
              key={to}
              to={to}
              end={end}
              title={collapsed ? label : undefined}
              className={({ isActive }) =>
                `flex items-center gap-2.5 px-2.5 py-2 rounded-lg text-[13px] font-medium transition-colors ${
                  isActive
                    ? "bg-brand/15 text-brand"
                    : "text-text-3 hover:text-text hover:bg-surface-2"
                } ${collapsed ? "justify-center" : ""}`
              }
            >
              <Icon size={16} aria-hidden />
              {!collapsed && <span className="truncate">{label}</span>}
            </NavLink>
          ))}
        </nav>

        {/* Collapse toggle */}
        <button
          onClick={toggle}
          aria-label={collapsed ? "사이드바 펼치기" : "사이드바 접기"}
          className="border-t border-line h-10 flex items-center justify-center text-text-3 hover:text-text hover:bg-surface-2"
        >
          {collapsed ? <ChevronRight size={16} aria-hidden /> : <ChevronLeft size={16} aria-hidden />}
        </button>
      </aside>

      {/* Mobile bottom tab bar (<md) — unchanged */}
      <nav className="md:hidden fixed bottom-0 left-0 right-0 bg-surface border-t border-line z-50 flex">
        {nav.map(({ to, label, Icon, end }) => (
          <NavLink
            key={to}
            to={to}
            end={end}
            className={({ isActive }) =>
              `flex-1 flex flex-col items-center py-2 gap-0.5 text-[10px] font-medium transition-colors ${
                isActive ? "text-brand" : "text-text-3"
              }`
            }
          >
            <Icon size={18} aria-hidden />
            <span>{label}</span>
          </NavLink>
        ))}
      </nav>
    </>
  );
}
```

- [ ] **Step 3: Typecheck**

```bash
cd frontend && npx tsc -b
```

If `zustand` isn't installed or `useSidebarStore` import errors, install (`npm install zustand`) or fix the path. Verify the project already uses Zustand (`grep -l "from \"zustand\"" frontend/src/`).

- [ ] **Step 4: Commit**

```bash
git add frontend/src/widgets/sidebar/Sidebar.tsx
git commit -m "feat(sidebar): add icons, collapse toggle, and logo badge header"
```

---

## Task 5: DashboardTopbar height + App layout margin

**Files:** Modify `frontend/src/widgets/dashboard-topbar/DashboardTopbar.tsx` and `frontend/src/app/App.tsx`

- [ ] **Step 1: DashboardTopbar — fix header height to 64px**

In `DashboardTopbar.tsx`, find the `<header className="sticky top-0 z-20 ...">` line and update the className:

```diff
- <header className="sticky top-0 z-20 flex items-center justify-between gap-4 bg-surface border-b border-line px-9 py-[18px]">
+ <header className="sticky top-0 z-20 h-16 flex items-center justify-between gap-4 bg-surface border-b border-line px-9">
```

(Replace `py-[18px]` with `h-16`.)

- [ ] **Step 2: App.tsx — main margin reflects sidebar state**

Read the file first:

```bash
cat frontend/src/app/App.tsx
```

Identify the `<main className="min-h-screen md:ml-14 xl:ml-52 ...">` line. Update to use the store:

```tsx
// frontend/src/app/App.tsx
// (preserve existing imports; add the next two)
import { useSidebarStore } from "@/shared/store/sidebarStore";

// Inside the App component body (or wherever <main> is rendered), replace the
// existing <main> with:
function MainArea({ children }: { children: React.ReactNode }) {
  const collapsed = useSidebarStore((s) => s.collapsed);
  return (
    <main
      className="min-h-screen pb-16 md:pb-0 transition-[margin] duration-150"
      style={{ marginLeft: typeof window !== "undefined" && window.innerWidth >= 768 ? (collapsed ? 48 : 208) : 0 }}
    >
      {children}
    </main>
  );
}
```

Then replace the bare `<main>` with `<MainArea>`. Alternatively (cleaner), inline the hook directly in App if the component already uses hooks — wrap `App` body to call `useSidebarStore`, then use `style={{ marginLeft: collapsed ? 48 : 208 }}` with a Tailwind responsive prefix simulated by checking viewport. Since Tailwind JIT does not support dynamic class names, the inline style is the correct approach.

**Important: avoid SSR/window references.** Use a CSS-only responsive trick: set CSS variables on the parent and let media queries decide:

Simpler, robust approach — set a CSS var on `<html>` and use it in `<main>`:

```tsx
// In App.tsx, at the top of the App component (after imports):
import { useEffect } from "react";
import { useSidebarStore } from "@/shared/store/sidebarStore";

// Inside App component body, BEFORE returning JSX:
const collapsed = useSidebarStore((s) => s.collapsed);
useEffect(() => {
  document.documentElement.style.setProperty(
    "--sidebar-w",
    collapsed ? "48px" : "208px",
  );
}, [collapsed]);
```

Then update `<main>` className:

```diff
- <main className="min-h-screen md:ml-14 xl:ml-52 pb-16 md:pb-0">
+ <main className="min-h-screen pb-16 md:pb-0 md:ml-[var(--sidebar-w)] transition-[margin] duration-150">
```

This way the margin honors the CSS var on md+ (mobile <md keeps 0 — mobile uses bottom tabs).

- [ ] **Step 3: Typecheck + build**

```bash
cd frontend && npx tsc -b && npm run build
```

Expected: no errors.

- [ ] **Step 4: Commit**

```bash
git add frontend/src/widgets/dashboard-topbar/DashboardTopbar.tsx frontend/src/app/App.tsx
git commit -m "feat(layout): align topbar to 64px and react main margin to sidebar collapse"
```

---

## Task 6: ExecutionTimeline infinite scroll

**Files:** Modify `frontend/src/widgets/execution-timeline/ExecutionTimeline.tsx`

- [ ] **Step 1: Replace the `useQuery` pair with `useInfiniteQuery` for DB + sentinel ref**

Read the existing file first to preserve the merge / dedup logic and JSX.

```bash
cat frontend/src/widgets/execution-timeline/ExecutionTimeline.tsx
```

Edit:
- Keep KIS `useQuery` unchanged.
- Replace the DB `useQuery` with:

```tsx
import { useInfiniteQuery } from "@tanstack/react-query";
import { useInfiniteScroll } from "@/shared/lib/useInfiniteScroll";

// inside the component:
const dbQuery = useInfiniteQuery({
  queryKey: ["tradesToday", today],
  queryFn: ({ pageParam = 1 }) =>
    tradeApi.getList({ from: today, to: today, page: pageParam, perPage: 10 }).then((r) => r.data),
  getNextPageParam: (last, all) => (last.items?.length === 10 ? all.length + 1 : undefined),
  initialPageParam: 1,
  refetchInterval: 15_000,
});

const dbItems = (dbQuery.data?.pages ?? []).flatMap((p) => p.items ?? []);
const rows = mergeRows(kis, dbItems);

const sentinelRef = useInfiniteScroll<HTMLLIElement>({
  enabled: !!dbQuery.hasNextPage && !dbQuery.isFetchingNextPage,
  onIntersect: () => dbQuery.fetchNextPage(),
});
```

- In the rendered `<ol>`, append a sentinel `<li ref={sentinelRef} />` after the last row, plus a loader strip:

```tsx
<ol>
  {rows.map((r) => (
    /* … existing row JSX … */
  ))}
  {dbQuery.hasNextPage && <li ref={sentinelRef} className="h-1" aria-hidden />}
  {dbQuery.isFetchingNextPage && (
    <li className="p-4 flex justify-center"><Spinner /></li>
  )}
</ol>
```

- Loading guard: replace the previous `l1 || l2` boolean with `l1 || dbQuery.isLoading`. The empty/no-rows logic stays the same (rows.length).

- [ ] **Step 2: Typecheck + build**

```bash
cd frontend && npx tsc -b && npm run build
```

Expected: no errors. If `tradeApi.getList` doesn't accept `page` (only `perPage`), open `frontend/src/entities/trade/api/*.ts` to confirm parameter name and adjust accordingly.

- [ ] **Step 3: Commit**

```bash
git add frontend/src/widgets/execution-timeline/ExecutionTimeline.tsx
git commit -m "feat(dashboard): paginate ExecutionTimeline with infinite scroll"
```

---

## Task 7: Integration verification

**Files:** none (verification only)

- [ ] **Step 1: Full typecheck + build + lint**

```bash
cd frontend && npx tsc -b && npm run lint && npm run build
```

Expected: no errors. Lint may have pre-existing `any` warnings — those are not this work's concern unless newly introduced.

- [ ] **Step 2: Cross-feature sanity**

Verify no other file imports a deleted symbol:

```bash
grep -rn "from \"@/shared/ui/Sparkline\"" frontend/src/ | head
```

`HeroNetAsset` should still be the only direct consumer. The exported `Sparkline` name is preserved.

- [ ] **Step 3: Manual smoke after deploy**

- Dashboard top: sidebar header bottom border y == topbar bottom border y.
- Sidebar: click chevron → collapse to 48px, label hides, icons remain; click again → expand. Refresh page → state persists.
- Menu icons render as lucide outline glyphs (not emojis).
- Hero card: sparkline curve is smooth (monotone), brand-colored gradient fill.
- 체결 내역: scrolls past 10 → spinner → 다음 10 loaded.

## Self-Review

- **Spec coverage:** §1 → Task 6; §2 → Task 5; §3 → Task 4; §4 → Tasks 3+4+5; §5 → Task 4; §6 → Task 1.
- **Placeholder scan:** no TBDs. Tailwind JIT dynamic-class issue addressed via CSS variable in Task 5.
- **Type consistency:** `useSidebarStore` selectors (`collapsed`, `toggle`) match across Sidebar/App. `Sparkline` interface unchanged so HeroNetAsset call sites work as-is.
