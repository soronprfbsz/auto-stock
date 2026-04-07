import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Card } from "@/shared/ui/Card";
import { EmptyState } from "@/shared/ui/EmptyState";
import { tradeApi } from "@/entities/trade/api";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";

const PER_PAGE = 10;

function StockRow({ s }: { s: { stockCode: string; stockName: string; strategyType?: string | null; totalTrades: number; avgBuyPrice: number; avgSellPrice: number; totalProfit: number; profitRate: number } }) {
  const profitClass = getPnlClass(s.totalProfit, "text-tx-2");
  return (
    <Link
      to={`/stocks/${s.stockCode}`}
      className="flex items-center justify-between py-2 px-3 rounded-lg bg-bg text-[13px] hover:bg-elevated transition-colors"
    >
      <div className="min-w-0">
        <span className="font-medium">{s.stockName}</span>
        <span className="text-tx-3 text-xs ml-1.5 num">{s.stockCode}</span>
        {s.strategyType && <span className={`text-[10px] font-medium ml-1.5 ${getStrategyColor(s.strategyType)}`}>{getStrategyLabel(s.strategyType)}</span>}
      </div>
      <div className="flex items-center gap-2 num text-xs shrink-0 ml-2">
        <span className="text-tx-3">{s.totalTrades}건</span>
        <span className="text-tx-2">
          {formatKrw(s.avgBuyPrice)}<span className="text-tx-3 mx-0.5">→</span>{formatKrw(s.avgSellPrice)}
        </span>
        <span className={`font-medium ${profitClass}`}>
          {s.totalProfit > 0 ? "+" : ""}{formatKrw(s.totalProfit)}
          <span className="ml-1">{formatPercent(s.profitRate)}</span>
        </span>
      </div>
    </Link>
  );
}

export function TodaySummary() {
  const [page, setPage] = useState(1);

  const { data: stockStats } = useQuery({
    queryKey: ["trades", "stats-by-stock", "today"],
    queryFn: () => tradeApi.getStatsByStock(undefined, undefined, "today").then((r) => r.data),
    refetchInterval: 60_000,
  });

  const sorted = [...(stockStats?.items ?? [])].sort(
    (a, b) => b.totalProfit - a.totalProfit,
  );
  const totalPages = Math.ceil(sorted.length / PER_PAGE);
  const pageItems = sorted.slice((page - 1) * PER_PAGE, page * PER_PAGE);

  return (
    <Card title="종목별 성과" className="h-full">
      {!sorted.length ? (
        <EmptyState icon="📊" message="매매 데이터 없음" description="거래가 체결되면 종목별 성과가 표시됩니다" className="py-4" />
      ) : (
        <>
          <div className="space-y-1">
            {pageItems.map((s) => <StockRow key={s.stockCode} s={s} />)}
          </div>
          <div className="flex items-center justify-between text-xs pt-2 mt-2 border-t border-border">
            <span className="text-tx-3">총 <span className="num text-tx-2">{sorted.length}</span>종목</span>
            {totalPages > 1 && (
              <div className="flex items-center gap-3">
                <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">이전</button>
                <span className="num text-tx-2">{page} / {totalPages}</span>
                <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">다음</button>
              </div>
            )}
          </div>
        </>
      )}
    </Card>
  );
}

export default TodaySummary;
