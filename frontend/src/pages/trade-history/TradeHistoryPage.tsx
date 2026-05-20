import { useState } from "react";
import { TradeTable } from "@/widgets/trade-table";
import { StatsContent } from "./StatsContent";
import { DateRangeFilter } from "@/shared/ui/DateRangeFilter";
import { useTradeHistoryDateRange } from "@/shared/hooks/useDateRangeStore";

const TABS = [
  { key: "trades", label: "체결 내역" },
  { key: "stats", label: "매매 통계" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

export function Component() {
  const [tab, setTab] = useState<TabKey>("trades");
  const dateRange = useTradeHistoryDateRange((s) => s.range);
  const setDateRange = useTradeHistoryDateRange((s) => s.setRange);

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">매매 이력</h1>
        <p className="text-xs md:text-sm text-text-3 mt-0.5">체결 내역과 종목별 손익 분석</p>
      </div>

      <div className="animate-in delay-1">
        <DateRangeFilter value={dateRange} onChange={setDateRange} />
      </div>

      <div className="flex gap-1 bg-bg rounded-lg p-1 animate-in delay-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${
              tab === t.key ? "bg-surface text-text shadow-sm" : "text-text-3 hover:text-text-2"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="animate-in delay-2">
        {tab === "trades" && <TradeTable dateRange={dateRange} />}
        {tab === "stats" && <StatsContent dateRange={dateRange} />}
      </div>
    </div>
  );
}
