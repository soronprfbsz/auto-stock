import type { StrategyFunnel } from "@/entities/screening";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import { formatDateTime } from "@/shared/lib/format-date";

interface FunnelCardProps {
  funnel: StrategyFunnel;
  onClick: () => void;
}

export function FunnelCard({ funnel, onClick }: FunnelCardProps) {
  const color = getStrategyColorValue(funnel.strategyType);
  const label = funnel.strategyLabel || getStrategyLabel(funnel.strategyType);
  const scanned = funnel.totalScanned;
  const candidates = funnel.candidatesPassed;
  const entries = funnel.entries;
  const passRatio = scanned > 0 ? Math.max((candidates / scanned) * 100, 4) : 0;
  const entryRatio = scanned > 0 && entries > 0 ? Math.max((entries / scanned) * 100, 4) : 0;

  return (
    <button
      onClick={onClick}
      className="ui-card w-full text-left p-4 hover:bg-surface-2/50 transition-colors"
      style={{ borderLeftWidth: 3, borderLeftColor: color }}
    >
      <div className="flex items-center justify-between mb-3">
        <span className="text-sm font-semibold" style={{ color }}>{label}</span>
        {funnel.latestScannedAt && (
          <span className="text-[10px] num text-text-3">{formatDateTime(funnel.latestScannedAt)}</span>
        )}
      </div>

      {/* 3-stage funnel bar: 스캔 → 후보 → 체결 */}
      <div className="flex items-center gap-1.5 mb-2">
        <div className="flex-1 min-w-0">
          <div
            className="h-1.5 rounded-full"
            style={{ width: "100%", backgroundColor: `${color}40` }}
          />
        </div>
        <div className="flex-1 min-w-0">
          <div
            className="h-1.5 rounded-full transition-all"
            style={{ width: `${passRatio}%`, backgroundColor: candidates > 0 ? color : `${color}30` }}
          />
        </div>
        <div className="flex-1 min-w-0">
          <div
            className="h-1.5 rounded-full transition-all"
            style={{ width: `${entryRatio}%`, backgroundColor: entries > 0 ? "var(--color-brand, #f5c451)" : `${color}30` }}
          />
        </div>
      </div>

      {/* Numbers — matches scan log message format */}
      <div className="flex items-center text-xs">
        <div className="flex items-center gap-1 flex-1 min-w-0">
          <span className="text-text-3">스캔</span>
          <span className="num font-medium text-text-2">{scanned.toLocaleString()}</span>
        </div>
        <span className="text-text-4 mx-1">&rarr;</span>
        <div className="flex items-center gap-1 flex-1 min-w-0">
          <span className="text-text-3">후보</span>
          <span className={`num font-medium ${candidates > 0 ? "text-text-2" : "text-text-3"}`}>
            {candidates.toLocaleString()}
          </span>
        </div>
        <span className="text-text-4 mx-1">&rarr;</span>
        <div className="flex items-center gap-1 flex-1 min-w-0">
          <span className="text-text-3">체결</span>
          <span className={`num font-medium ${entries > 0 ? "text-brand" : "text-text-3"}`}>
            {entries.toLocaleString()}
          </span>
        </div>
      </div>
    </button>
  );
}
