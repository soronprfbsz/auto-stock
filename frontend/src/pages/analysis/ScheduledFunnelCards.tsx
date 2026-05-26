import { useQuery } from "@tanstack/react-query";
import { Spinner } from "@/shared/ui/Spinner";
import { EmptyState } from "@/shared/ui/EmptyState";
import { DateRangeFilter, dateRangeToParams } from "@/shared/ui/DateRangeFilter";
import { useAnalysisDateRange } from "@/shared/hooks/useDateRangeStore";
import { screeningApi, type StrategyFunnel } from "@/entities/screening";
import { FunnelCard } from "@/widgets/funnel-card/FunnelCard";

const STRATEGY_ORDER = ["swing", "swing_rsi_momentum", "swing_ma20_pullback", "closing_price", "breakout", "pullback"];

interface Props {
  onSelectStrategy: (strategyType: string) => void;
}

export function ScheduledFunnelCards({ onSelectStrategy }: Props) {
  const dateRange = useAnalysisDateRange((s) => s.range);
  const setDateRange = useAnalysisDateRange((s) => s.setRange);
  const dtParams = dateRangeToParams(dateRange);

  const { data, isLoading } = useQuery({
    queryKey: ["funnel-summary", "scheduled", dateRange],
    queryFn: () => screeningApi.getFunnelSummary({ tab: "scheduled", ...dtParams }),
  });

  const funnels = data?.items ?? [];
  const sorted = STRATEGY_ORDER.map((st) => funnels.find((f) => f.strategyType === st)).filter(Boolean) as StrategyFunnel[];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <p className="text-xs text-text-3">예약형 전략의 기간 누적 스크리닝 퍼널입니다. 카드를 클릭하면 후보 종목을 확인할 수 있습니다.</p>
        <DateRangeFilter value={dateRange} onChange={setDateRange} />
      </div>
      {isLoading ? <Spinner /> : !sorted.length ? (
        <div className="ui-card"><EmptyState icon="📊" message="스크리닝 데이터가 없습니다" description="전략 스캔이 실행되면 여기에 표시됩니다" /></div>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
          {sorted.map((f) => <FunnelCard key={f.strategyType} funnel={f} onClick={() => onSelectStrategy(f.strategyType)} />)}
        </div>
      )}
    </div>
  );
}
