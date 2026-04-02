import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Card } from "@/shared/ui/Card";
import { EmptyState } from "@/shared/ui/EmptyState";
import { portfolioApi } from "@/entities/portfolio/api";
import { tradeApi } from "@/entities/trade/api";
import { formatKrw } from "@/shared/lib/format-number";
import { getStrategyLabel } from "@/shared/lib/strategy-label";

function StockRow({ s }: { s: { stockCode: string; stockName: string; strategyType?: string | null; totalTrades: number; avgBuyPrice: number; avgSellPrice: number; totalProfit: number } }) {
  const profitClass = s.totalProfit > 0 ? "c-up" : s.totalProfit < 0 ? "c-down" : "text-tx-2";
  return (
    <Link
      to={`/stocks/${s.stockCode}`}
      className="flex items-center justify-between py-2 px-3 rounded-lg bg-bg text-[13px] hover:bg-elevated transition-colors"
    >
      <div className="min-w-0">
        <span className="font-medium">{s.stockName}</span>
        <span className="text-tx-3 text-xs ml-1.5 num">{s.stockCode}</span>
        {s.strategyType && <span className="text-[10px] text-tx-3 ml-1.5">{getStrategyLabel(s.strategyType)}</span>}
      </div>
      <div className="flex items-center gap-2 num text-xs shrink-0 ml-2">
        <span className="text-tx-3">{s.totalTrades}건</span>
        <span className="text-tx-2">
          {formatKrw(s.avgBuyPrice)}<span className="text-tx-3 mx-0.5">→</span>{formatKrw(s.avgSellPrice)}
        </span>
        <span className={`font-medium ${profitClass}`}>
          {s.totalProfit > 0 ? "+" : ""}{formatKrw(s.totalProfit)}
        </span>
      </div>
    </Link>
  );
}

export function TodaySummary() {
  const { data: todayData } = useQuery({
    queryKey: ["portfolio", "today-trades"],
    queryFn: () => portfolioApi.getTodayTrades().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const { data: stockStats } = useQuery({
    queryKey: ["trades", "stats-by-stock"],
    queryFn: () => tradeApi.getStatsByStock().then((r) => r.data),
    refetchInterval: 60_000,
  });

  const todayTrades = todayData?.totalCount ?? 0;
  const todayNetBuy = (todayData?.buyAmount ?? 0) - (todayData?.sellAmount ?? 0);
  const profitColor = todayNetBuy > 0 ? "c-up" : todayNetBuy < 0 ? "c-down" : "text-tx-2";

  const sorted = [...(stockStats?.items ?? [])].sort(
    (a, b) => b.totalProfit - a.totalProfit,
  );
  const topStocks = sorted.slice(0, 3);
  const bottomStocks = sorted.filter((s) => s.totalProfit < 0).slice(-2).reverse();

  return (
    <Card title="종목별 성과" className="h-full">
      <div className="flex items-center gap-3 mb-3 pb-2.5 border-b border-border">
        <div>
          <span className="text-[11px] text-tx-3">오늘 거래</span>
          <p className="text-sm font-bold num">{todayTrades}<span className="text-xs font-normal text-tx-3 ml-0.5">건</span></p>
        </div>
        <div className="w-px h-7 bg-border" />
        <div>
          <span className="text-[11px] text-tx-3">오늘 순매수</span>
          <p className={`text-sm font-bold num ${profitColor}`}>{formatKrw(todayNetBuy)}</p>
        </div>
      </div>

      {!sorted.length ? (
        <EmptyState icon="📊" message="매매 데이터 없음" description="거래가 체결되면 종목별 성과가 표시됩니다" className="py-4" />
      ) : (
        <div className="space-y-1">
          {topStocks.map((s) => <StockRow key={s.stockCode} s={s} />)}
          {bottomStocks.length > 0 && (
            <>
              <div className="border-t border-border my-1" />
              {bottomStocks.map((s) => <StockRow key={s.stockCode} s={s} />)}
            </>
          )}
        </div>
      )}
    </Card>
  );
}

export default TodaySummary;
