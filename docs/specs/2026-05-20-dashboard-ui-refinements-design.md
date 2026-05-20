# Dashboard UI Refinements — 설계 문서

- 날짜: 2026-05-20
- 상태: 승인됨
- Wise UI Phase 1(`22b7f5c`) 직후의 추가 UX 다듬기.

## 배경

대시보드 재구축 직후 6가지 UX 보완 요구:
1. ExecutionTimeline 무한 스크롤 (기본 10개)
2. DashboardTopbar와 Sidebar 헤더 높이 정렬
3. Sidebar 메뉴 아이콘을 lucide-react로 교체
4. Sidebar 접기/펼치기
5. Sidebar 헤더에 로고 배지 + 제품명 디자인
6. Hero 카드 sparkline을 차트 라이브러리(recharts)로 재구현

## 설계

### 1. ExecutionTimeline 무한 스크롤

- `widgets/execution-timeline/ExecutionTimeline.tsx`의 두 `useQuery`를 다음과 같이 재구성:
  - KIS executions: 기존 `useQuery` 유지 (페이지네이션 없음, 1회 호출).
  - DB trades: `useInfiniteQuery({ queryKey: ["tradesToday", today], queryFn: ({pageParam=1}) => tradeApi.getList({ from, to, page: pageParam, perPage: 10 }), getNextPageParam: (last, all) => last.items?.length === 10 ? all.length + 1 : undefined })`.
- KIS rows + 모든 fetched DB pages.items를 평탄화해 dedup 후 시간 내림차순 정렬.
- IntersectionObserver hook `shared/lib/useInfiniteScroll.ts`로 sentinel(`<li ref>`) 가시화 시 `fetchNextPage()`.
- `isFetchingNextPage`일 때 하단에 `<Spinner />`, `hasNextPage===false`이면 "더 이상 없음" 캡션.

### 2. Topbar / Sidebar 헤더 높이 정렬

- 양쪽 헤더 영역에 동일한 `h-16` (64px) 적용.
  - `DashboardTopbar`의 `<header>`: 현재 `py-[18px]` → `h-16`로 명시.
  - `Sidebar`의 로고 헤더 영역(`<div className="px-5 py-5 border-b border-line">`): `h-16 flex items-center` 로 변경.
- 두 영역의 bottom-border가 동일 y에서 일직선이 됨.

### 3. 메뉴 아이콘 (lucide-react)

- 이모지 제거. 16px 아이콘:
  | 메뉴 | 컴포넌트 |
  |---|---|
  | 대시보드 | `LayoutGrid` |
  | 보유 종목 | `Briefcase` |
  | 매매 이력 | `ListOrdered` |
  | 분석 | `BarChart3` |
  | 전략 설정 | `Settings` |
  | 종목 검색 | `Search` |
- 텍스트 옆 정렬, `gap-2.5`.

### 4. 사이드바 접기/펼치기

- 상태: `useSidebarStore` (Zustand, `persist` 미들웨어로 localStorage 키 `sidebar-collapsed` 영속).
  ```typescript
  interface SidebarState {
    collapsed: boolean;
    toggle: () => void;
    setCollapsed: (v: boolean) => void;
  }
  ```
- 사이드바 폭: `style={{ width: collapsed ? 48 : 208 }}` (Tailwind JIT 동적 클래스 회피).
- 접힘 상태에서 label 숨김(아이콘만), 펼침 상태에서 정상 표시.
- 토글 버튼: 사이드바 하단에 `<button>` + `ChevronLeft`/`ChevronRight` 아이콘, `aria-label="사이드바 접기/펼치기"`.
- `App.tsx`의 `<main>` 좌측 여백도 `style={{ marginLeft: collapsed ? 48 : 208 }}`으로 반응.
- 기존 md~xl 태블릿 분기(`hidden md:flex xl:hidden w-14`) 제거 — md 이상에서는 항상 접기 기능이 있는 단일 사이드바.

### 5. 로고 배지 + 제품명

- Sidebar 헤더 좌측: 32px 원형 배지.
  - 배경 `bg-brand`, 내부 글자 "A" `font-bold`, 글자색은 `var(--color-brand-ink)` (실용적으로 `text-[color:var(--color-brand-ink)]` 또는 인라인 style).
- 우측: 펼침 상태에서만 표시.
  - 1행: "Auto Stock" `text-sm font-bold`.
  - 2행: "AI 자동매매 시스템" `text-[11px] text-text-3`.

### 6. Hero sparkline → recharts AreaChart

- `frontend/src/shared/ui/Sparkline.tsx` 내부 구현 교체. 외부 시그니처(`values, height, className`) 유지 → `HeroNetAsset` 등 호출부 변경 없음.
- 빈/단일 값 fallback("데이터 수집 중") 유지.
- 신규 구현:
  ```tsx
  <ResponsiveContainer width="100%" height={height}>
    <AreaChart data={values.map((v, i) => ({ i, v }))} margin={{ top:0, right:0, bottom:0, left:0 }}>
      <defs>
        <linearGradient id={gradientId} x1="0" y1="0" x2="0" y2="1">
          <stop offset="0%"   stopColor="var(--color-brand)" stopOpacity={0.30}/>
          <stop offset="100%" stopColor="var(--color-brand)" stopOpacity={0}/>
        </linearGradient>
      </defs>
      <XAxis hide dataKey="i"/>
      <YAxis hide domain={["auto","auto"]}/>
      <Area type="monotone" dataKey="v" stroke="var(--color-brand)" strokeWidth={2.5}
            fill={`url(#${gradientId})`} dot={false} isAnimationActive={false}/>
    </AreaChart>
  </ResponsiveContainer>
  ```
- `gradientId`는 컴포넌트마다 고유하게 `useId()`로 생성 (멀티 인스턴스 안전).

## 파일 변경 요약

- 수정: `frontend/src/widgets/sidebar/Sidebar.tsx` (아이콘·접기·로고·md-xl 분기 정리)
- 수정: `frontend/src/widgets/dashboard-topbar/DashboardTopbar.tsx` (높이 h-16)
- 수정: `frontend/src/widgets/execution-timeline/ExecutionTimeline.tsx` (`useInfiniteQuery`)
- 수정: `frontend/src/shared/ui/Sparkline.tsx` (recharts AreaChart)
- 수정: `frontend/src/app/App.tsx` (사이드바 폭 반응형 main margin)
- 신규: `frontend/src/shared/store/sidebarStore.ts`
- 신규: `frontend/src/shared/lib/useInfiniteScroll.ts`

## 비목표

- 모바일(<md) 하단 탭바 구조 변경 없음 (접기 미적용).
- 라이트 테마·브랜드 컬러 픽커는 여전히 out of scope.
- 사이드바 외부 클릭 자동 접힘 없음 (수동 토글만).

## 검증

- `npx tsc -b && npm run build` 통과.
- 비주얼: 헤더 높이 정렬, 사이드바 접기/펼치기 토글, Hero sparkline 부드러운 곡선, ExecutionTimeline 스크롤 시 다음 페이지 로드.
