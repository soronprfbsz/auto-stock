import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio";
import { formatKrw } from "@/shared/lib/format-number";
import { StockListCard } from "@/shared/ui/StockListCard";
import type { StockListItem } from "@/shared/ui/StockListCard";

export function HoldingsSummary() {
  const { data, isLoading } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const items: StockListItem[] = (data?.items ?? []).map((h) => {
    const totalCost = h.averagePrice * h.quantity;
    return {
      stockCode: h.stockCode,
      stockName: h.stockName,
      strategies: h.strategyType ? [h.strategyType] : [],
      rate: h.profitRate,
      subText: `${formatKrw(h.averagePrice)} · ${h.quantity}주 = ${formatKrw(totalCost)}`,
    };
  });

  return (
    <StockListCard
      title="보유 종목"
      items={items}
      isLoading={isLoading}
      emptyIcon="💼"
      emptyMessage="보유 종목 없음"
      emptyDesc="매수가 체결되면 표시됩니다"
    />
  );
}

export default HoldingsSummary;
