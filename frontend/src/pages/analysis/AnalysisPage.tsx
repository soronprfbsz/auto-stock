import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { BuyCandidatesContent } from "../strategy/BuyCandidatesContent";
import { ScreeningLogContent } from "../trade-history/ScreeningLogContent";
import { AiLogContent } from "../trade-history/AiLogContent";

const TABS = [
  { key: "candidates", label: "매수 대상" },
  { key: "screening-log", label: "스크리닝 로그" },
  { key: "ai-log", label: "AI 판단 로그" },
] as const;
type TabKey = (typeof TABS)[number]["key"];

const TAB_KEYS = new Set<string>(TABS.map((t) => t.key));

export function Component() {
  const [searchParams, setSearchParams] = useSearchParams();
  const initialTab = searchParams.get("tab");
  const [tab, setTab] = useState<TabKey>(
    initialTab && TAB_KEYS.has(initialTab) ? (initialTab as TabKey) : "candidates",
  );
  const initialStrategy = searchParams.get("strategy") ?? undefined;

  const handleTabChange = (key: TabKey) => {
    setTab(key);
    setSearchParams({}, { replace: true });
  };

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">분석</h1>
        <p className="text-xs md:text-sm text-tx-3 mt-0.5">전략별 스크리닝 결과, AI 판단 이력, 매수 대상 관리</p>
      </div>

      <div className="flex gap-1 bg-bg rounded-lg p-1 animate-in delay-1">
        {TABS.map((t) => (
          <button
            key={t.key}
            onClick={() => handleTabChange(t.key)}
            className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${
              tab === t.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"
            }`}
          >
            {t.label}
          </button>
        ))}
      </div>

      <div className="animate-in delay-2">
        {tab === "candidates" && <BuyCandidatesContent />}
        {tab === "screening-log" && <ScreeningLogContent />}
        {tab === "ai-log" && <AiLogContent initialStrategy={initialStrategy} />}
      </div>
    </div>
  );
}
