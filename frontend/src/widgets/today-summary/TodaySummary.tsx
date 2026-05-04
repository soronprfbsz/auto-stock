import { useQuery } from "@tanstack/react-query";
import { tradeApi } from "@/entities/trade";
import { formatSignedKrw } from "@/shared/lib/format-number";
import { StockListCard } from "@/shared/ui/StockListCard";
import type { StockListItem } from "@/shared/ui/StockListCard";

export function TodaySummary() {
  const { data: stockStats, isLoading } = useQuery({
    queryKey: ["trades", "stats-by-stock", "today"],
    queryFn: () => tradeApi.getStatsByStock({ period: "today" }).then((r) => r.data),
    refetchInterval: 60_000,
  });

  const items: StockListItem[] = [...(stockStats?.items ?? [])]
    .sort((a, b) => new Date(b.lastSellAt ?? 0).getTime() - new Date(a.lastSellAt ?? 0).getTime())
    .map((s) => ({
      stockCode: s.stockCode,
      stockName: s.stockName,
      strategies: s.strategyType ? [s.strategyType] : [],
      rate: s.profitRate,
      subText: `${formatSignedKrw(s.totalProfit)} · ${s.totalTrades}건`,
    }));

  return (
    <StockListCard
      title="종목별 손익"
      items={items}
      isLoading={isLoading}
      emptyIcon="📊"
      emptyMessage="매매 데이터 없음"
      emptyDesc="체결이 완료되면 종목별 손익이 표시됩니다"
    />
  );
}

export default TodaySummary;
