import { PortfolioSummary } from "@/widgets/portfolio-summary/PortfolioSummary";
import { PerformanceSummary } from "@/widgets/performance-summary/PerformanceSummary";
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

      {/* 엔진 컨트롤 바 — 최상단 전체 너비 */}
      <div className="animate-in delay-1"><EngineStatus /></div>

      {/* 포트폴리오 요약 — 5 metric cards */}
      <div className="animate-in delay-2"><PortfolioSummary /></div>

      {/* 매매 성과 — 4 metric cards */}
      <div className="animate-in delay-2"><PerformanceSummary /></div>

      {/* 스크리너 / 보유 종목 — 2-col 동일 높이 */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-3 md:gap-4 items-stretch">
        <div className="animate-in delay-3 flex flex-col"><ScreenerStatus /></div>
        <div className="animate-in delay-3 flex flex-col"><HoldingsSummary /></div>
      </div>

      {/* 최근 매매 */}
      <div className="animate-in delay-4"><TradeTable /></div>
    </div>
  );
}
