import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { ArrowLeft, ChevronRight } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { StrategyFilterChips } from "@/shared/ui/StrategyFilterChips";
import { DateRangeFilter, dateRangeToParams } from "@/shared/ui/DateRangeFilter";
import { useAnalysisDateRange } from "@/shared/hooks/useDateRangeStore";
import { apiClient } from "@/shared/api/client";
import { formatDateTime } from "@/shared/lib/format-date";
import { useStrategyFilter } from "@/shared/hooks/useStrategyFilter";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import { StrategyChip } from "@/shared/ui/StrategyChip";
import usePagination from "@/shared/hooks/usePagination";
import { PaginationControls } from "@/shared/ui/PaginationControls";

interface ScanLog {
  id: string;
  strategyConfigId: string | null;
  strategyType: string;
  scannedAt: string;
  totalChecked: number;
  candidatesFound: number;
  candidatesPassed: number;
  entries: number;
  status: string;
  message: string;
  strategyLabel: string | null;
  strategyColor: string | null;
}

function splitMessageForList(message: string): { listMessage: string; rejectionMessage: string | null } {
  if (!message) return { listMessage: "", rejectionMessage: null };
  const m = message.match(/\s*\|?\s*탈락\s*:/);
  const idx = m?.index ?? -1;
  if (idx < 0) return { listMessage: message, rejectionMessage: null };
  const markerLen = m?.[0].length ?? 0;
  return {
    listMessage: message.slice(0, idx).trim(),
    rejectionMessage: message.slice(idx + markerLen).trim() || null,
  };
}


interface ScreeningLogContentProps {
  onDrilldown?: (scanLogId: string, summary: string) => void;
  /** 특정 전략으로 고정 필터링 (실시간 전략 2depth에서 사용) */
  fixedStrategyType?: string;
  /** 뒤로가기 핸들러 */
  onBack?: () => void;
}

export function ScreeningLogContent({ onDrilldown, fixedStrategyType, onBack }: ScreeningLogContentProps = {}) {
  const { strategies, excluded, toggle, resetAll, strategyTypeParam } = useStrategyFilter();
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();
  const dateRange = useAnalysisDateRange((s) => s.range);
  const setDateRange = useAnalysisDateRange((s) => s.setRange);

  const effectiveStrategyType = fixedStrategyType || strategyTypeParam;
  const dtParams = dateRangeToParams(dateRange);
  const { data, isLoading } = useQuery({
    queryKey: ["scan-logs", page, effectiveStrategyType, dateRange],
    queryFn: () =>
      apiClient
        .get<{ items: ScanLog[]; pagination: { totalCount: number; totalPages: number } }>("/scan-logs", {
          params: {
            page,
            perPage,
            ...(effectiveStrategyType && { strategyType: effectiveStrategyType }),
            from: dtParams.from,
            to: dtParams.to,
          },
        })
        .then((r) => r.data),
  });

  const logs = data?.items ?? [];

  return (
    <div className="space-y-4">
      {/* 뒤로가기 + 전략 라벨 (fixedStrategyType 모드) */}
      {fixedStrategyType && onBack ? (
        <div className="flex items-center gap-3">
          <button onClick={onBack} className="flex items-center gap-1 text-xs text-text-3 hover:text-text-2 transition-colors">
            <ArrowLeft size={14} />돌아가기
          </button>
          <span className="text-sm font-semibold px-2 py-0.5 rounded" style={{ color: getStrategyColorValue(fixedStrategyType), backgroundColor: `${getStrategyColorValue(fixedStrategyType)}15` }}>
            {getStrategyLabel(fixedStrategyType)}
          </span>
          <span className="text-xs text-text-3">스크리닝 시점별 이력</span>
        </div>
      ) : (
        <p className="text-xs text-text-3">전략별 스크리닝 실행 이력입니다. 매수 후보가 있는 행을 클릭하면 상세 분석 결과를 확인할 수 있습니다.</p>
      )}

      {/* 필터 영역 */}
      <div className="flex flex-wrap items-center gap-3">
        {!fixedStrategyType && (
          <>
            <StrategyFilterChips
              strategies={strategies}
              excluded={excluded}
              onToggle={toggle}
              onResetAll={resetAll}
            />
            <div className="w-px h-5 bg-line" />
          </>
        )}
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
            const hasEntries = log.entries > 0;
            const { listMessage } = splitMessageForList(log.message || "");
            // 드릴다운 허용 조건:
            // - 후보가 있거나
            // - 통과가 있거나
            // - 스캔 대상이 1건 이상인 경우(0건 통과 원인 분석용)
            const canDrilldown = log.candidatesFound > 0 || log.candidatesPassed > 0 || log.totalChecked > 0;
            const statusColor =
              log.status === "no_data" ? "text-text-3"
              : log.status === "error" ? "text-up-400"
              : hasEntries ? "text-brand"
              : "text-text-2";
            const borderClass = hasEntries ? "border-brand/40" : hasPassed ? "border-brand/15" : "";

            const content = (
              <div className={`ui-card overflow-hidden ${canDrilldown ? `cursor-pointer hover:bg-surface-2 ${borderClass}` : ""}`}>
                <div className="p-3 md:p-4">
                  {/* 모바일: 세로 스택 / 데스크톱: 가로 */}
                  <div className="flex flex-col gap-1.5 md:flex-row md:items-center md:gap-4">
                    <div className="flex items-center gap-2 md:gap-4">
                      <span className="text-[11px] num text-text-3 shrink-0">{formatDateTime(log.scannedAt)}</span>
                      <StrategyChip
                        strategyType={log.strategyType}
                        label={log.strategyLabel || undefined}
                        className="shrink-0"
                      />
                    </div>
                    <p className={`text-xs md:text-sm md:flex-1 md:min-w-0 ${statusColor}`}>{listMessage || "스캔 완료"}</p>
                    <div className="flex items-center justify-between md:justify-end gap-3">
                      <div className="flex items-center gap-3 text-[11px] num">
                        <span className="text-text-3">스캔 <span className="text-text-2 font-medium">{log.totalChecked}</span></span>
                        <span className="text-text-3">후보 <span className={`font-medium ${hasPassed ? "text-text-2" : "text-text-3"}`}>{log.candidatesPassed}</span></span>
                        <span className="text-text-3">체결 <span className={`font-medium ${hasEntries ? "text-brand" : "text-text-3"}`}>{log.entries}</span></span>
                      </div>
                      {canDrilldown && <ChevronRight size={14} className="text-text-3 shrink-0" />}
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
        <PaginationControls
          current={page}
          total={data.pagination.totalPages}
          totalCount={data.pagination.totalCount}
          onPrev={handlePrevPage}
          onNext={handleNextPage}
          className="px-0 md:px-0 py-0 border-t-0"
        />
      )}
    </div>
  );
}
