/**
 * 보유종목의 currentPrice/evalAmount/profitLoss/profitRate를 실시간 가격으로 재계산.
 * `useLivePrices` 결과를 REST로 받은 보유종목에 덮어쓸 때 쓴다.
 * live가 falsy면 원본 그대로 반환(부분 갱신 안전).
 */
export interface LivePriceTarget {
  averagePrice: number;
  quantity: number;
  currentPrice: number;
  evalAmount: number;
  profitLoss: number;
  profitRate: number;
}

export function applyLivePrice<T extends LivePriceTarget>(h: T, live: number | undefined): T {
  if (!live) return h;
  return {
    ...h,
    currentPrice: live,
    evalAmount: live * h.quantity,
    profitLoss: (live - h.averagePrice) * h.quantity,
    profitRate: h.averagePrice ? ((live - h.averagePrice) / h.averagePrice) * 100 : h.profitRate,
  };
}
