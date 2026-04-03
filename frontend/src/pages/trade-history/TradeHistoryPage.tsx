import { useState } from "react";
import TradeTable from "@/widgets/trade-table/TradeTable";
import { StatsContent } from "./StatsContent";
import { AiLogContent } from "./AiLogContent";
import { ScreeningLogContent } from "./ScreeningLogContent";

const TABS = [
  { key: "trades", label: "거래 내역" },
  { key: "stats", label: "매매 통계" },
  { key: "ai-log", label: "AI 판단 로그" },
  { key: "screening-log", label: "스크리닝 로그" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

export function Component() {
  const [tab, setTab] = useState<TabKey>("trades");

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">매매 이력</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">거래 내역, 성과 분석, AI 판단 기록</p>
      </div>

      <div className="flex gap-1 bg-bg rounded-lg p-1 animate-in delay-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => setTab(t.key)}
            className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${
              tab === t.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="animate-in delay-2">
        {tab === "trades" && <TradeTable />}
        {tab === "stats" && <StatsContent />}
        {tab === "ai-log" && <AiLogContent />}
        {tab === "screening-log" && <ScreeningLogContent />}
      </div>
    </div>
  );
}
