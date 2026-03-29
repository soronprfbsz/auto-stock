import { PortfolioSummary } from "@/widgets/portfolio-summary/PortfolioSummary";
import EngineStatus from "@/widgets/engine-status/EngineStatus";
import { ScreenerStatus } from "@/widgets/screener-status/ScreenerStatus";
import TradeTable from "@/widgets/trade-table/TradeTable";
import StartEngineButton from "@/features/engine/start-engine/StartEngineButton";
import StopEngineButton from "@/features/engine/stop-engine/StopEngineButton";

export function Component() {
  return (
    <div className="space-y-5">
      <div className="flex items-center justify-between animate-enter">
        <h1 className="text-lg font-semibold text-tx">대시보드</h1>
        <div className="flex gap-2">
          <StartEngineButton />
          <StopEngineButton />
        </div>
      </div>

      <div className="animate-enter delay-1">
        <PortfolioSummary />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="animate-enter delay-2">
          <EngineStatus />
        </div>
        <div className="animate-enter delay-3">
          <ScreenerStatus />
        </div>
      </div>

      <div className="animate-enter delay-4">
        <div className="v-card">
          <div className="flex items-center justify-between px-4 py-3 border-b border-white/[0.06]">
            <span className="text-[11px] font-medium uppercase tracking-[0.06em] text-tx-3">최근 매매</span>
          </div>
          <div className="p-4">
            <TradeTable />
          </div>
        </div>
      </div>
    </div>
  );
}
