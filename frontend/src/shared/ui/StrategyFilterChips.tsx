/**
 * 전략 필터 칩 컴포넌트
 *
 * 기본: 모든 전략이 활성(칩 색상 표시)
 * X 클릭 → 비활성(흐리게) → 해당 전략 제외
 * 비활성 칩 클릭 → 다시 활성
 */

import { X, RotateCcw } from "lucide-react";
import type { StrategyFilterItem } from "@/shared/hooks/useStrategyFilter";

const COLOR_MAP: Record<string, string> = {
  blue: "bg-blue-500/20 text-blue-400 border-blue-500/30",
  purple: "bg-purple-500/20 text-purple-400 border-purple-500/30",
  orange: "bg-orange-500/20 text-orange-400 border-orange-500/30",
  emerald: "bg-emerald-500/20 text-emerald-400 border-emerald-500/30",
  fuchsia: "bg-fuchsia-500/20 text-fuchsia-400 border-fuchsia-500/30",
  red: "bg-red-500/20 text-red-400 border-red-500/30",
  cyan: "bg-cyan-500/20 text-cyan-400 border-cyan-500/30",
  amber: "bg-amber-500/20 text-amber-400 border-amber-500/30",
  gray: "bg-gray-500/20 text-gray-400 border-gray-500/30",
};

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
        const colorClass = isActive
          ? COLOR_MAP[s.color] ?? COLOR_MAP.gray
          : INACTIVE_STYLE;

        return (
          <button
            key={s.key}
            onClick={() => onToggle(s.key)}
            className={`
              inline-flex items-center gap-1 px-2.5 py-1 text-xs
              rounded-full border transition-all cursor-pointer
              ${colorClass}
              ${isActive ? "hover:opacity-80" : "hover:opacity-60"}
            `}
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
