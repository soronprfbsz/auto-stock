/**
 * 페이지별 기간 필터 상태 — 뒤로가기/뎁스 이동 시 유지, 새로고침 시 초기화 (in-memory).
 *
 * 분석 페이지와 거래기록 페이지의 의미가 달라서 스토어를 분리.
 */

import { create } from "zustand";
import { getDefaultDateRange, type DateRange } from "@/shared/ui/DateRangeFilter";

interface DateRangeState {
  range: DateRange;
  setRange: (range: DateRange) => void;
}

export const useAnalysisDateRange = create<DateRangeState>((set) => ({
  range: getDefaultDateRange(),
  setRange: (range) => set({ range }),
}));

export const useTradeHistoryDateRange = create<DateRangeState>((set) => ({
  range: getDefaultDateRange(),
  setRange: (range) => set({ range }),
}));
