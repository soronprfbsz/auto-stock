import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { ArrowLeft, ChevronRight } from "lucide-react";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { Badge } from "@/shared/ui/Badge";
import { DateRangeFilter, dateRangeToParams } from "@/shared/ui/DateRangeFilter";
import { useAnalysisDateRange } from "@/shared/hooks/useDateRangeStore";
import { PaginationControls } from "@/shared/ui/PaginationControls";
import usePagination from "@/shared/hooks/usePagination";
import { getStrategyLabel, getStrategyColorValue } from "@/shared/lib/strategy-label";
import { formatKrw } from "@/shared/lib/format-number";
import { screeningApi, type CandidateSummary } from "@/entities/screening";
import { PHASE_CONFIG } from "@/widgets/pipeline-timeline";

type PhaseCategory = "all" | "pass" | "entry" | "block";
const PHASE_FILTERS: { key: PhaseCategory; label: string }[] = [
  { key: "all", label: "전체" },
  { key: "pass", label: "필터통과" },
  { key: "entry", label: "매수후보" },
  { key: "block", label: "탈락" },
];
const PHASE_MAP: Record<PhaseCategory, string | undefined> = {
  all: undefined,
  pass: "score_pass,quality_pass,ai_pass,entry,entry_approved",
  entry: "entry,entry_approved",
  block: "score_block,quality_block,ai_block,risk_block,max_holdings_block,regime_blocked,entry_rejected",
};

interface Props {
  strategyType: string;
  onBack: () => void;
  onSelectStock: (stockCode: string, stockName: string, pipelineId: string | null, strategyType: string) => void;
}

export function CandidateListContent({ strategyType, onBack, onSelectStock }: Props) {
  const [phaseFilter, setPhaseFilter] = useState<PhaseCategory>("all");
  const dateRange = useAnalysisDateRange((s) => s.range);
  const setDateRange = useAnalysisDateRange((s) => s.setRange);
  const { page, perPage, handleNextPage, handlePrevPage } = usePagination();
  const dtParams = dateRangeToParams(dateRange);
  const color = getStrategyColorValue(strategyType);

  const { data, isLoading } = useQuery({
    queryKey: ["candidates", strategyType, phaseFilter, page, dateRange],
    queryFn: () => screeningApi.getCandidates({
      strategyType, phase: PHASE_MAP[phaseFilter], page, perPage, ...dtParams,
    }),
  });

  const items = data?.items ?? [];

  return (
    <div className="space-y-4">
      <div className="flex items-center gap-3">
        <button onClick={onBack} className="flex items-center gap-1 text-xs text-text-3 hover:text-text-2 transition-colors">
          <ArrowLeft size={14} />돌아가기
        </button>
        <span className="text-sm font-semibold px-2 py-0.5 rounded" style={{ color, backgroundColor: `${color}15` }}>
          {getStrategyLabel(strategyType)}
        </span>
      </div>

      <div className="flex flex-wrap items-center gap-3">
        <div className="flex gap-1 bg-bg rounded-lg p-0.5">
          {PHASE_FILTERS.map((f) => (
            <button key={f.key} onClick={() => setPhaseFilter(f.key)}
              className={`px-3 py-1.5 text-xs rounded-md transition-colors ${phaseFilter === f.key ? "bg-surface text-text shadow-sm" : "text-text-3 hover:text-text-2"}`}
            >{f.label}</button>
          ))}
        </div>
        <div className="w-px h-5 bg-line" />
        <DateRangeFilter value={dateRange} onChange={setDateRange} />
      </div>

      {isLoading ? <Spinner /> : !items.length ? (
        <div className="ui-card"><EmptyState icon="🔍" message="해당 조건의 후보 종목이 없습니다" /></div>
      ) : (
        <div className="space-y-1">
          {items.map((c: CandidateSummary) => {
            const phaseInfo = PHASE_CONFIG[c.latestPhase] ?? { label: c.latestPhase, variant: "default" as const };
            return (
              <button key={`${c.stockCode}-${c.pipelineId}`}
                onClick={() => onSelectStock(c.stockCode, c.stockName, c.pipelineId, c.strategyType)}
                className="ui-card w-full text-left px-4 py-3 flex items-center justify-between hover:bg-surface-2/50 transition-colors"
                style={{ borderLeftWidth: 2, borderLeftColor: `${color}60` }}
              >
                <div className="flex items-center gap-3 min-w-0 flex-1">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="font-semibold text-sm">{c.stockName}</span>
                      <span className="text-text-3 text-xs num">{c.stockCode}</span>
                    </div>
                    {c.latestDetail && <p className="text-[11px] text-text-3 truncate mt-0.5">{c.latestDetail}</p>}
                  </div>
                </div>
                <div className="flex items-center gap-3 shrink-0">
                  {c.priceAtEvent != null && <span className="text-xs num text-text-2">{formatKrw(c.priceAtEvent)}</span>}
                  {c.latestScore != null && <span className="text-xs num text-text-2">{c.latestScore.toFixed(0)}점</span>}
                  <Badge variant={phaseInfo.variant}>{phaseInfo.label}</Badge>
                  <span className="text-[10px] text-text-4 num">{c.phaseCount}단계</span>
                  <ChevronRight size={14} className="text-text-4" />
                </div>
              </button>
            );
          })}
        </div>
      )}

      {data?.pagination && data.pagination.totalCount > 0 && (
        <PaginationControls current={page} total={data.pagination.totalPages} totalCount={data.pagination.totalCount} onPrev={handlePrevPage} onNext={handleNextPage} />
      )}
    </div>
  );
}
