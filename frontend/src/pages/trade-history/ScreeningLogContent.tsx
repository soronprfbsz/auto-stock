import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ChevronRight } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyFilterChips } from "@/shared/ui/StrategyFilterChips";
import { DateRangeFilter, getDefaultDateRange, dateRangeToParams } from "@/shared/ui/DateRangeFilter";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import { useStrategyFilter } from "@/shared/hooks/useStrategyFilter";
import { getStrategyColor } from "@/shared/lib/strategy-label";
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


export function ScreeningLogContent({ onDrilldown }: { onDrilldown?: (scanLogId: string, summary: string) => void } = {}) {
  const { strategies, excluded, toggle, resetAll, strategyTypeParam } = useStrategyFilter();
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();
  const [dateRange, setDateRange] = useState(getDefaultDateRange);

  const dtParams = dateRangeToParams(dateRange);
  const { data, isLoading } = useQuery({
    queryKey: ["scan-logs", page, strategyTypeParam, dateRange],
    queryFn: () =>
      apiClient
        .get<{ items: ScanLog[]; pagination: { totalCount: number; totalPages: number } }>("/scan-logs", {
          params: {
            page,
            perPage,
            ...(strategyTypeParam && { strategyType: strategyTypeParam }),
            from: dtParams.from,
            to: dtParams.to,
          },
        })
        .then((r) => r.data),
  });

  const logs = data?.items ?? [];

  return (
    <div className="space-y-4">
      <p className="text-xs text-tx-3">전략별 스크리닝 실행 이력입니다. 매수 후보가 있는 행을 클릭하면 상세 분석 결과를 확인할 수 있습니다.</p>

      {/* 필터 영역 */}
      <div className="flex flex-wrap items-center gap-3">
        <StrategyFilterChips
          strategies={strategies}
          excluded={excluded}
          onToggle={toggle}
          onResetAll={resetAll}
        />
        <div className="w-px h-5 bg-border" />
        <DateRangeFilter value={dateRange} onChange={setDateRange} />
      </div>

      {/* 로그 리스트 */}
      {isLoading ? (
        <Spinner />
      ) : !logs.length ? (
        <div className="ui-card"><EmptyState icon="📋" message="스크리닝 로그가 없습니다" description="전략 스캔이 실행되면 여기에 기록됩니다" /></div>
      ) : (
        <div className="space-y-1.5">
          {logs.map((log) => {
            const hasPassed = log.candidatesPassed > 0;
            // 드릴다운 허용 조건: 1차 후보(found)가 있거나 최종 통과(passed)가 있을 때.
            // 일부 전략(scalping_momentum 등)은 candidates_found 를 기록하지 않아
            // passed 만으로 판정해야 하는 경우가 있음.
            const canDrilldown = log.candidatesFound > 0 || log.candidatesPassed > 0;
            const statusColor = log.status === "no_data" ? "text-tx-3" : log.status === "error" ? "text-red-400" : hasPassed ? "text-gold" : "text-tx-2";

            const content = (
              <div className={`ui-card overflow-hidden ${canDrilldown ? `cursor-pointer hover:bg-elevated ${hasPassed ? "border-gold/20" : ""}` : ""}`}>
                <div className="p-3 md:p-4">
                  {/* 모바일: 세로 스택 / 데스크톱: 가로 */}
                  <div className="flex flex-col gap-1.5 md:flex-row md:items-center md:gap-4">
                    <div className="flex items-center gap-2 md:gap-4">
                      <span className="text-[11px] num text-tx-3 shrink-0">{formatDateTime(log.scannedAt)}</span>
                      <span className={`text-xs font-medium shrink-0 ${getStrategyColor(log.strategyType)}`}>
                        {log.strategyLabel || log.strategyType}
                      </span>
                    </div>
                    <p className={`text-xs md:text-sm md:flex-1 md:min-w-0 ${statusColor}`}>{log.message || "스캔 완료"}</p>
                    <div className="flex items-center justify-between md:justify-end gap-3">
                      <div className="flex items-center gap-3 text-[11px] num">
                        <span className="text-tx-3">스캔 <span className="text-tx-2 font-medium">{log.totalChecked}</span></span>
                        <span className="text-tx-3">후보 <span className={`font-medium ${hasPassed ? "text-gold" : "text-tx-3"}`}>{log.candidatesPassed}</span></span>
                      </div>
                      {canDrilldown && <ChevronRight size={14} className="text-tx-3 shrink-0" />}
                    </div>
                  </div>
                </div>
              </div>
            );

            if (canDrilldown && onDrilldown) {
              const summary = `${formatDateTime(log.scannedAt)}  ${log.strategyLabel || log.strategyType}  ${log.message || ""}`;
              return (
                <div key={log.id} onClick={() => onDrilldown(log.id, summary)} className="cursor-pointer">
                  {content}
                </div>
              );
            }
            if (canDrilldown) {
              return (
                <Link key={log.id} to={`/analysis?tab=screening-log&scanLogId=${log.id}`} className="block">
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
