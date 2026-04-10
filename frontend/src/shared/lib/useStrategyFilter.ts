/**
 * 전략 필터 상태 관리 훅
 *
 * 기본: 모든 전략 활성 (excluded 비어있음)
 * X 클릭: excluded에 추가 → 해당 전략 숨김
 * 재클릭: excluded에서 제거 → 다시 표시
 */

import { useCallback, useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { strategyApi } from "@/entities/strategy/api/strategyApi";
import { getStrategyColorKey, initStrategyLabels } from "@/shared/lib/strategy-label";

export interface StrategyFilterItem {
  key: string;
  label: string;
  color: string;
}

export function useStrategyFilter() {
  const [excluded, setExcluded] = useState<Set<string>>(new Set());

  // DB에서 활성 전략 목록 로드
  const { data: configs } = useQuery({
    queryKey: ["strategy-configs"],
    queryFn: strategyApi.getList,
    staleTime: 5 * 60 * 1000, // 5분 캐시
  });

  // 라벨/색상 초기화
  if (configs) initStrategyLabels(configs as any);

  // 활성 전략만 필터 항목으로 변환
  const strategies: StrategyFilterItem[] = useMemo(() => {
    if (!configs) return [];
    return configs
      .filter((c) => c.category === "strategy" && c.isActive)
      .sort((a, b) => (a.sortOrder ?? 99) - (b.sortOrder ?? 99))
      .map((c) => ({
        key: String((c.config as any).strategy_type ?? (c.config as any).strategyType ?? ""),
        label: c.displayName,
        color: getStrategyColorKey(String((c.config as any).strategy_type ?? (c.config as any).strategyType ?? "")),
      }))
      .filter((s) => s.key);
  }, [configs]);

  const toggle = useCallback((key: string) => {
    setExcluded((prev) => {
      const next = new Set(prev);
      if (next.has(key)) {
        next.delete(key);
      } else {
        next.add(key);
      }
      return next;
    });
  }, []);

  const resetAll = useCallback(() => {
    setExcluded(new Set());
  }, []);

  // API 쿼리 파라미터 생성: 제외되지 않은 전략만 쉼표 구분
  const strategyTypeParam: string | undefined = useMemo(() => {
    if (excluded.size === 0) return undefined; // 전체
    const included = strategies.filter((s) => !excluded.has(s.key)).map((s) => s.key);
    if (included.length === 0) return "__none__"; // 전부 제외 → 빈 결과
    if (included.length === strategies.length) return undefined; // 전체
    return included.join(",");
  }, [excluded, strategies]);

  return {
    strategies,
    excluded,
    toggle,
    resetAll,
    strategyTypeParam,
  };
}
