import { useQuery } from "@tanstack/react-query";
import { tradeApi } from "@/entities/trade/api";
import { formatSignedKrw } from "@/shared/lib/format-number";
import { StockListCard } from "@/shared/ui/StockListCard";
import type { StockListItem } from "@/shared/ui/StockListCard";

export function TodaySummary() {
  const { data: stockStats } = useQuery({
    queryKey: ["trades", "stats-by-stock", "today"],
    queryFn: () => tradeApi.getStatsByStock(undefined, undefined, "today").then((r) => r.data),
    refetchInterval: 60_000,
  });

  const items: StockListItem[] = [...(stockStats?.items ?? [])]
    .sort((a, b) => new Date(b.lastSellAt ?? 0).getTime() - new Date(a.lastSellAt ?? 0).getTime())
    .map((s) => ({
      stockCode: s.stockCode,
      stockName: s.stockName,
      strategies: s.strategyTypes?.length ? s.strategyTypes : s.strategyType ? [s.strategyType] : [],
      rate: s.profitRate,
      subText: `${formatSignedKrw(s.totalProfit)} · ${s.totalTrades}건`,
    }));

  return (
    <StockListCard
      title="종목별 성과"
      items={items}
      emptyIcon="📊"
      emptyMessage="매매 데이터 없음"
      emptyDesc="거래가 체결되면 종목별 성과가 표시됩니다"
    />
  );
}

export default TodaySummary;
