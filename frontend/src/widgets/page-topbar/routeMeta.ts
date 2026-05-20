// frontend/src/widgets/page-topbar/routeMeta.ts
export interface PageMeta {
  title: string;
}

const STATIC: Record<string, PageMeta> = {
  "/":         { title: "대시보드" },
  "/holdings": { title: "보유 종목" },
  "/trades":   { title: "매매 이력" },
  "/analysis": { title: "분석" },
  "/strategy": { title: "전략 설정" },
  "/stocks":   { title: "종목 검색" },
};

const FALLBACK: PageMeta = { title: "대시보드" };
const STOCK_DETAIL: PageMeta = { title: "종목 상세" };

/**
 * Resolve the page title for a given pathname.
 * Dynamic stock-detail routes (`/stocks/<code>`, not `/stocks` exact) get
 * their own meta; everything else falls back to the dashboard meta.
 */
export function resolvePageMeta(pathname: string): PageMeta {
  const exact = STATIC[pathname];
  if (exact) return exact;
  if (pathname.startsWith("/stocks/")) return STOCK_DETAIL;
  return FALLBACK;
}
