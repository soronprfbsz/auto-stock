import { useState } from "react";
import { useSearchParams } from "react-router-dom";
import { ScheduledFunnelCards } from "./ScheduledFunnelCards";
import { RealtimeFunnelCards } from "./RealtimeFunnelCards";
import { CandidateListContent } from "./CandidateListContent";
import { BlacklistContent } from "./BlacklistContent";
import { ScreeningLogContent } from "../trade-history/ScreeningLogContent";
import { ScanDetailContent } from "../trade-history/ScanDetailContent";

const REALTIME_STRATEGIES = new Set(["scalping", "scalping_morning", "daytrading"]);

const TABS = [
  { key: "realtime", label: "실시간" },
  { key: "scheduled", label: "예약형" },
  { key: "blacklist", label: "차단 종목" },
] as const;
type TabKey = (typeof TABS)[number]["key"];
const TAB_KEYS = new Set<string>(TABS.map((t) => t.key));

type Depth =
  | { level: "funnel" }
  | { level: "candidates"; strategyType: string }
  | { level: "scanLogs"; strategyType: string }
  | { level: "scanDetail"; strategyType: string; scanLogId: string; summary: string }
  | { level: "pipeline"; stockCode: string; stockName: string; pipelineId: string | null; strategyType: string };

export function Component() {
  const [searchParams, setSearchParams] = useSearchParams();
  const [depth, setDepth] = useState<Depth>({ level: "funnel" });

  const tabParam = searchParams.get("tab");
  const tab: TabKey = tabParam && TAB_KEYS.has(tabParam) ? (tabParam as TabKey) : "realtime";

  const handleTabChange = (key: TabKey) => {
    setDepth({ level: "funnel" });
    setSearchParams({ tab: key }, { replace: true });
  };

  const handleSelectStrategy = (strategyType: string) => {
    if (REALTIME_STRATEGIES.has(strategyType)) {
      setDepth({ level: "scanLogs", strategyType });
    } else {
      setDepth({ level: "candidates", strategyType });
    }
  };

  return (
    <div className="space-y-4 md:space-y-5">
      <div className="animate-in">
        <h1 className="text-lg md:text-xl font-bold">분석 — 스크리닝</h1>
        <p className="text-xs md:text-sm text-text-3 mt-0.5">전략별 스크리닝 퍼널 · 후보 종목 · 파이프라인 분석</p>
      </div>

      {depth.level === "funnel" && (
        <div className="flex gap-1 bg-bg rounded-lg p-1 animate-in delay-1">
          {TABS.map((t) => (
            <button
              key={t.key}
              onClick={() => handleTabChange(t.key)}
              className={`flex-1 py-2 text-xs font-medium rounded-md transition-colors ${
                tab === t.key ? "bg-surface text-text shadow-sm" : "text-text-3 hover:text-text-2"
              }`}
            >
              {t.label}
            </button>
          ))}
        </div>
      )}

      <div className="animate-in delay-2">
        {/* 1depth: 퍼널 카드 */}
        {depth.level === "funnel" && tab === "realtime" && (
          <RealtimeFunnelCards onSelectStrategy={handleSelectStrategy} />
        )}
        {depth.level === "funnel" && tab === "scheduled" && (
          <ScheduledFunnelCards onSelectStrategy={handleSelectStrategy} />
        )}
        {depth.level === "funnel" && tab === "blacklist" && <BlacklistContent />}

        {/* 2depth 예약형: 후보 종목 리스트 */}
        {depth.level === "candidates" && (
          <CandidateListContent
            strategyType={depth.strategyType}
            onBack={() => setDepth({ level: "funnel" })}
            onSelectStock={(code, name, pipeId, st) =>
              setDepth({ level: "pipeline", stockCode: code, stockName: name, pipelineId: pipeId, strategyType: st })
            }
          />
        )}

        {/* 2depth 실시간: 스크리닝 시점별 로그 */}
        {depth.level === "scanLogs" && (
          <ScreeningLogContent
            fixedStrategyType={depth.strategyType}
            onBack={() => setDepth({ level: "funnel" })}
            onDrilldown={(scanLogId, summary) =>
              setDepth({ level: "scanDetail", strategyType: depth.strategyType, scanLogId, summary })
            }
          />
        )}

        {/* 3depth 실시간: 해당 시점의 종목 리스트 */}
        {depth.level === "scanDetail" && (
          <ScanDetailContent
            scanLogId={depth.scanLogId}
            summary={depth.summary}
            onBack={() => setDepth({ level: "scanLogs", strategyType: depth.strategyType })}
          />
        )}

        {/* 3depth 예약형 / 4depth 실시간: 파이프라인 상세 */}
        {depth.level === "pipeline" && (
          <ScanDetailContent
            scanLogId=""
            pipelineId={depth.pipelineId}
            stockCode={depth.stockCode}
            stockName={depth.stockName}
            strategyType={depth.strategyType}
            onBack={() => setDepth({ level: "candidates", strategyType: depth.strategyType })}
          />
        )}
      </div>
    </div>
  );
}
