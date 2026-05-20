// frontend/src/widgets/page-topbar/routeMeta.ts
export interface PageMeta {
  title: string;
  subtitle: string;
}

const STATIC: Record<string, PageMeta> = {
  "/":         { title: "대시보드",  subtitle: "AI 자동매매 현황" },
  "/holdings": { title: "보유 종목", subtitle: "실시간 평가 손익" },
  "/trades":   { title: "매매 이력", subtitle: "전체 거래 기록" },
  "/analysis": { title: "분석",      subtitle: "후보·체결 파이프라인" },
  "/strategy": { title: "전략 설정", subtitle: "전략별 파라미터" },
  "/stocks":   { title: "종목 검색", subtitle: "종목 마스터" },
};

const FALLBACK: PageMeta = { title: "대시보드", subtitle: "AI 자동매매 현황" };
const STOCK_DETAIL: PageMeta = { title: "종목 상세", subtitle: "종목 정보" };

/**
 * Resolve the page title/subtitle for a given pathname.
 * Dynamic stock-detail routes (`/stocks/<code>`, not `/stocks` exact) get
 * their own meta; everything else falls back to the dashboard meta.
 */
export function resolvePageMeta(pathname: string): PageMeta {
  const exact = STATIC[pathname];
  if (exact) return exact;
  if (pathname.startsWith("/stocks/")) return STOCK_DETAIL;
  return FALLBACK;
}
