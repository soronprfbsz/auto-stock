import { PortfolioSummary } from "@/widgets/portfolio-summary/PortfolioSummary";
import EngineStatus from "@/widgets/engine-status/EngineStatus";
import { ScreenerStatus } from "@/widgets/screener-status/ScreenerStatus";
import TradeTable from "@/widgets/trade-table/TradeTable";
import { HoldingsSummary } from "@/widgets/holdings-summary/HoldingsSummary";

export function Component() {
  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">대시보드</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">AI 자동매매 현황</p>
      </div>
      <div className="animate-in delay-1"><PortfolioSummary /></div>
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-3 md:gap-4">
        <div className="animate-in delay-2"><EngineStatus /></div>
        <div className="animate-in delay-3"><ScreenerStatus /></div>
      </div>
      <div className="animate-in delay-3">
        <HoldingsSummary />
      </div>
      <div className="animate-in delay-4"><TradeTable /></div>
    </div>
  );
}
