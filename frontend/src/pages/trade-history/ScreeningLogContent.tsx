import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ChevronRight } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import usePagination from "@/shared/hooks/usePagination";

interface ScanLog {
  id: string;
  strategyConfigId: string | null;
  strategyType: string;
  scannedAt: string;
  totalChecked: number;
  candidatesFound: number;
  candidatesPassed: number;
  status: string;
  message: string;
  strategyLabel: string | null;
  strategyColor: string | null;
}

type StrategyFilter = "all" | "swing" | "swing_rsi_momentum" | "closing_price" | "breakout" | "pullback" | "scalping";

const STRATEGY_FILTERS: { key: StrategyFilter; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "swing", label: "스윙(공시)" },
  { key: "swing_rsi_momentum", label: "스윙(RSI)" },
  { key: "closing_price", label: "Dante" },
  { key: "breakout", label: "종가돌파추격" },
  { key: "pullback", label: "눌림목반등" },
  { key: "scalping", label: "스캘핑" },
];

const COLOR_MAP: Record<string, string> = {
  blue: "text-blue-400",
  purple: "text-purple-400",
  orange: "text-orange-400",
  emerald: "text-emerald-400",
  red: "text-red-400",
};

function getColorClass(color: string | null): string {
  return color ? COLOR_MAP[color] ?? "text-tx-3" : "text-tx-3";
}

export function ScreeningLogContent() {
  const [strategyFilter, setStrategyFilter] = useState<StrategyFilter>("all");
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();

  const { data, isLoading } = useQuery({
    queryKey: ["scan-logs", page, strategyFilter],
    queryFn: () =>
      apiClient
        .get<{ items: ScanLog[]; pagination: { totalCount: number; totalPages: number } }>("/scan-logs", {
          params: {
            page,
            perPage,
            ...(strategyFilter !== "all" && { strategyType: strategyFilter }),
          },
        })
        .then((r) => r.data),
  });

  const logs = data?.items ?? [];

  return (
    <div className="space-y-4">
      <p className="text-xs text-tx-3">전략별 스크리닝 실행 이력입니다. 매수 후보가 있는 행을 클릭하면 AI 분석 결과를 확인할 수 있습니다.</p>

      {/* 전략 필터 */}
      <div className="flex gap-1 bg-bg rounded-lg p-0.5">
        {STRATEGY_FILTERS.map((f) => (
          <button
            key={f.key}
            onClick={() => setStrategyFilter(f.key)}
            className={`px-3 py-1.5 text-xs rounded-md transition-colors ${strategyFilter === f.key ? "bg-card text-tx shadow-sm" : "text-tx-3 hover:text-tx-2"}`}
          >{f.label}</button>
        ))}
      </div>

      {/* 로그 리스트 */}
      {isLoading ? (
        <Spinner />
      ) : !logs.length ? (
        <div className="ui-card"><EmptyState icon="📋" message="스크리닝 로그가 없습니다" description="전략 스캔이 실행되면 여기에 기록됩니다" /></div>
      ) : (
        <div className="space-y-1.5">
          {logs.map((log) => {
            const hasCandidates = log.candidatesPassed > 0;
            const statusColor = log.status === "no_data" ? "text-tx-3" : log.status === "error" ? "text-red-400" : hasCandidates ? "text-gold" : "text-tx-2";

            const content = (
              <div className={`ui-card overflow-hidden ${hasCandidates ? "border-gold/20 cursor-pointer hover:bg-elevated" : ""}`}>
                <div className="p-4 flex items-center gap-4">
                  {/* 시간 */}
                  <div className="shrink-0 w-36">
                    <p className="text-xs num text-tx-3">{formatDateTime(log.scannedAt)}</p>
                  </div>

                  {/* 전략 */}
                  <div className="shrink-0 w-20">
                    <span className={`text-xs font-medium ${getColorClass(log.strategyColor)}`}>
                      {log.strategyLabel || log.strategyType}
                    </span>
                  </div>

                  {/* 결과 요약 */}
                  <div className="flex-1 min-w-0">
                    <p className={`text-sm ${statusColor}`}>{log.message || "스캔 완료"}</p>
                  </div>

                  {/* 수치 */}
                  <div className="flex items-center gap-3 shrink-0 text-xs num">
                    <div className="text-center">
                      <p className="text-tx-3">스캔</p>
                      <p className="text-tx-2 font-medium">{log.totalChecked}</p>
                    </div>
                    <div className="text-center">
                      <p className="text-tx-3">후보</p>
                      <p className={`font-medium ${hasCandidates ? "text-gold" : "text-tx-3"}`}>{log.candidatesPassed}</p>
                    </div>
                  </div>

                  {/* 드릴다운 화살표 */}
                  {hasCandidates ? (
                    <ChevronRight size={16} className="text-tx-3 shrink-0" />
                  ) : (
                    <div className="w-4 shrink-0" />
                  )}
                </div>
              </div>
            );

            if (hasCandidates) {
              return (
                <Link
                  key={log.id}
                  to={`/analysis?tab=ai-log&strategy=${log.strategyType}`}
                  className="block"
                >
                  {content}
                </Link>
              );
            }
            return <div key={log.id}>{content}</div>;
          })}
        </div>
      )}

      {/* 페이지네이션 */}
      {data?.pagination && data.pagination.totalCount > 0 && (
        <div className="flex items-center justify-between text-xs">
          <span className="text-tx-3">총 <span className="num text-tx-2">{data.pagination.totalCount}</span>건</span>
          {data.pagination.totalPages > 1 && (
            <div className="flex items-center gap-3">
              <button onClick={handlePrevPage} disabled={page <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">이전</button>
              <span className="num text-tx-2">{page} / {data.pagination.totalPages}</span>
              <button onClick={handleNextPage} disabled={page >= data.pagination.totalPages} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">다음</button>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
