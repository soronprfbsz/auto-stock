/**
 * 전략 필터 칩 컴포넌트
 *
 * 기본: 모든 전략이 활성(칩 색상 표시)
 * X 클릭 → 비활성(흐리게) → 해당 전략 제외
 * 비활성 칩 클릭 → 다시 활성
 */

import { X, RotateCcw } from "lucide-react";
import type { StrategyFilterItem } from "@/shared/hooks/useStrategyFilter";
import { getStrategyColorValue } from "@/shared/lib/strategy-label";

const INACTIVE_STYLE = "bg-bg text-text-3 border-line opacity-40";

interface StrategyFilterChipsProps {
  strategies: StrategyFilterItem[];
  excluded: Set<string>;
  onToggle: (key: string) => void;
  onResetAll: () => void;
}

export function StrategyFilterChips({
  strategies,
  excluded,
  onToggle,
  onResetAll,
}: StrategyFilterChipsProps) {
  const hasExcluded = excluded.size > 0;

  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {strategies.map((s) => {
        const isActive = !excluded.has(s.key);
        const hex = getStrategyColorValue(s.key);

        return (
          <button
            key={s.key}
            onClick={() => onToggle(s.key)}
            className={`
              inline-flex items-center gap-1 px-2.5 py-1 text-xs
              rounded-full border transition-all cursor-pointer
              ${isActive ? "hover:opacity-80" : `${INACTIVE_STYLE} hover:opacity-60`}
            `}
            style={isActive ? { backgroundColor: `${hex}33`, color: hex, borderColor: `${hex}4D` } : undefined}
          >
            <span>{s.label}</span>
            {isActive && (
              <X
                size={12}
                className="opacity-60 hover:opacity-100"
                onClick={(e) => {
                  e.stopPropagation();
                  onToggle(s.key);
                }}
              />
            )}
          </button>
        );
      })}

      {hasExcluded && (
        <button
          onClick={onResetAll}
          className="inline-flex items-center gap-1 px-2 py-1 text-xs text-text-3 hover:text-text-2 transition-colors"
          title="전체 초기화"
        >
          <RotateCcw size={12} />
          <span>초기화</span>
        </button>
      )}
    </div>
  );
}
