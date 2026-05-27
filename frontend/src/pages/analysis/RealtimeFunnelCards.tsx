import { useQuery } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { DateRangeFilter, dateRangeToParams } from "@/shared/ui/DateRangeFilter";
import { useAnalysisDateRange } from "@/shared/hooks/useDateRangeStore";
import { screeningApi, type StrategyFunnel } from "@/entities/screening";
import { FunnelCard } from "@/widgets/funnel-card/FunnelCard";

const STRATEGY_ORDER = ["scalping", "scalping_morning", "daytrading"];

interface Props {
  onSelectStrategy: (strategyType: string) => void;
}

export function RealtimeFunnelCards({ onSelectStrategy }: Props) {
  const dateRange = useAnalysisDateRange((s) => s.range);
  const setDateRange = useAnalysisDateRange((s) => s.setRange);
  const dtParams = dateRangeToParams(dateRange);

  const { data, isLoading } = useQuery({
    queryKey: ["funnel-summary", "realtime", dateRange],
    queryFn: () => screeningApi.getFunnelSummary({ tab: "realtime", ...dtParams }),
  });

  const funnels = data?.items ?? [];
  const sorted = STRATEGY_ORDER.map((st) => funnels.find((f) => f.strategyType === st)).filter(Boolean) as StrategyFunnel[];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-text-3">실시간 전략의 고유 종목 수 기준 퍼널입니다. 같은 종목이 여러 번 스캔되어도 1회로 집계됩니다.</p>
        <DateRangeFilter value={dateRange} onChange={setDateRange} />
      </div>
      {isLoading ? <Spinner /> : !sorted.length ? (
        <div className="ui-card"><EmptyState icon="⚡" message="스크리닝 데이터가 없습니다" description="전략 스캔이 실행되면 여기에 표시됩니다" /></div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {sorted.map((f) => <FunnelCard key={f.strategyType} funnel={f} onClick={() => onSelectStrategy(f.strategyType)} />)}
        </div>
      )}
    </div>
  );
}
