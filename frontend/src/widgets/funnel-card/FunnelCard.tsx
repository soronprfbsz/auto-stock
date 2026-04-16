import type { StrategyFunnel } from "@/entities/screening";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import { formatDateTime } from "@/shared/lib/format-date";

interface FunnelCardProps {
  funnel: StrategyFunnel;
  onClick: () => void;
}

const STAGES = [
  { key: "totalScanned" as const, label: "스캔" },
  { key: "candidatesFound" as const, label: "후보" },
  { key: "filterPassed" as const, label: "필터" },
  { key: "candidatesPassed" as const, label: "매수" },
];

export function FunnelCard({ funnel, onClick }: FunnelCardProps) {
  const color = funnel.strategyColor ? `#${funnel.strategyColor}` : getStrategyColorValue(funnel.strategyType);
  const label = funnel.strategyLabel || getStrategyLabel(funnel.strategyType);
  const max = Math.max(funnel.totalScanned, 1);

  return (
    <button
      onClick={onClick}
      className="ui-card w-full text-left p-4 hover:bg-elevated/50 transition-colors"
      style={{ borderLeftWidth: 3, borderLeftColor: color }}
    >
      <div className="flex items-center justify-between mb-3">
        <span className="text-sm font-semibold" style={{ color }}>{label}</span>
        {funnel.latestScannedAt && (
          <span className="text-[10px] num text-tx-3">{formatDateTime(funnel.latestScannedAt)}</span>
        )}
      </div>

      {/* Funnel bars */}
      <div className="flex items-center gap-1.5 mb-2">
        {STAGES.map((stage, i) => {
          const value = funnel[stage.key];
          const width = Math.max((value / max) * 100, 4);
          return (
            <div key={stage.key} className="flex-1 min-w-0">
              <div
                className="h-1.5 rounded-full transition-all"
                style={{
                  width: `${width}%`,
                  backgroundColor: i === STAGES.length - 1 && value > 0 ? color : `${color}${i === 0 ? "30" : i === 1 ? "50" : "80"}`,
                }}
              />
            </div>
          );
        })}
      </div>

      {/* Numbers */}
      <div className="flex items-center text-[11px]">
        {STAGES.map((stage, i) => {
          const value = funnel[stage.key];
          const isHighlight = i === STAGES.length - 1 && value > 0;
          return (
            <div key={stage.key} className="flex items-center gap-0.5 flex-1 min-w-0">
              <span className="text-tx-3">{stage.label}</span>
              <span className={`num font-medium ${isHighlight ? "text-gold" : "text-tx-2"}`}>{value.toLocaleString()}</span>
              {i < STAGES.length - 1 && <span className="text-tx-4 mx-0.5">&rarr;</span>}
            </div>
          );
        })}
      </div>

      {funnel.scanCount > 0 && (
        <div className="mt-2 text-[10px] text-tx-4">{funnel.scanCount}회 스캔</div>
      )}
    </button>
  );
}
