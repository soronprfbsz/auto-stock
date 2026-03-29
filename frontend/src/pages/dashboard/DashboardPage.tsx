import { PortfolioSummary } from "@/widgets/portfolio-summary/PortfolioSummary";
import EngineStatus from "@/widgets/engine-status/EngineStatus";
import { ScreenerStatus } from "@/widgets/screener-status/ScreenerStatus";
import TradeTable from "@/widgets/trade-table/TradeTable";
import Card from "@/shared/ui/Card";
import StartEngineButton from "@/features/engine/start-engine/StartEngineButton";
import StopEngineButton from "@/features/engine/stop-engine/StopEngineButton";

export function Component() {
  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex items-center justify-between animate-fade-in-up">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-text-primary">대시보드</h1>
          <p className="text-sm text-text-muted mt-1">AI 자동매매 시스템 현황</p>
        </div>
        <div className="flex gap-2">
          <StartEngineButton />
          <StopEngineButton />
        </div>
      </div>

      {/* Portfolio Summary */}
      <div className="animate-fade-in-up stagger-1">
        <PortfolioSummary />
      </div>

      {/* Status Row */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
        <div className="animate-fade-in-up stagger-2">
          <EngineStatus />
        </div>
        <div className="animate-fade-in-up stagger-3">
          <ScreenerStatus />
        </div>
      </div>

      {/* Recent Trades */}
      <div className="animate-fade-in-up stagger-4">
        <Card title="최근 매매">
          <TradeTable />
        </Card>
      </div>
    </div>
  );
}
