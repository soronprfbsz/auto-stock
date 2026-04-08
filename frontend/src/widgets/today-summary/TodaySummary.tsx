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

function StockRow({ s }: { s: { stockCode: string; stockName: string; strategyType?: string | null; strategyTypes?: string[]; totalTrades: number; avgBuyPrice: number; avgSellPrice: number; totalProfit: number; profitRate: number; lastSellAt?: string | null } }) {
  const profitClass = getPnlClass(s.totalProfit, "text-tx-3");
  const strategyTypes = s.strategyTypes?.length ? s.strategyTypes : (s.strategyType ? [s.strategyType] : []);

  // 전략 칩 배경색 매핑
  const chipBgMap: Record<string, string> = {
    "text-blue-400": "bg-blue-500/10",
    "text-purple-400": "bg-purple-500/10",
    "text-orange-400": "bg-orange-500/10",
    "text-emerald-400": "bg-emerald-500/10",
    "text-red-400": "bg-red-500/10",
    "text-cyan-400": "bg-cyan-500/10",
    "text-amber-400": "bg-amber-500/10",
    "text-fuchsia-400": "bg-fuchsia-500/10",
  };
  const chipBg = chipBgMap[strategyColor] ?? "bg-tx-3/10";

  return (
    <Link
      to={`/stocks/${s.stockCode}`}
      className="flex items-center justify-between py-2 px-1 hover:bg-elevated/50 transition-colors -mx-1 rounded"
    >
      <div className="min-w-0">
        <div className="flex items-center gap-2">
          <span className="text-[13px] font-medium text-tx">{s.stockName}</span>
        </div>
        {strategyTypes.length > 0 && (
          <div className="flex flex-wrap items-center gap-1 mt-1">
            {strategyTypes.map((strategyType) => {
              const strategyColor = getStrategyColor(strategyType);
              const chipBg = chipBgMap[strategyColor] ?? "bg-tx-3/10";
              return (
                <span key={strategyType} className={`inline-flex items-center px-2 py-0.5 rounded-full text-[10px] font-medium ${strategyColor} ${chipBg}`}>
                  {getStrategyLabel(strategyType)}
                </span>
              );
            })}
          </div>
        )}
        <div className="text-[11px] text-tx-3 num mt-0.5">{s.stockCode}</div>
      </div>
      <div className="text-right shrink-0 ml-4">
        <div className={`text-[13px] font-semibold num ${profitClass}`}>
          {formatPercent(s.profitRate)}
        </div>
        <div className="text-[11px] text-tx-3 num mt-0.5">
          {formatKrw(s.totalProfit)} · {s.totalTrades}건
        </div>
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
    (a, b) => new Date(b.lastSellAt ?? 0).getTime() - new Date(a.lastSellAt ?? 0).getTime(),
  );
  const totalPages = Math.ceil(sorted.length / PER_PAGE);
  const pageItems = sorted.slice((page - 1) * PER_PAGE, page * PER_PAGE);

  return (
    <Card title="종목별 성과" className="h-full [&>div:last-child]:pt-0 [&>div:last-child]:px-4 [&>div:last-child]:md:px-5 [&>div:last-child]:pb-3">
      {!sorted.length ? (
        <EmptyState icon="📊" message="매매 데이터 없음" description="거래가 체결되면 종목별 성과가 표시됩니다" className="py-4" />
      ) : (
        <>
          <div className="divide-y divide-border">
            {pageItems.map((s) => <StockRow key={s.stockCode} s={s} />)}
          </div>
          {totalPages > 1 && (
            <div className="flex items-center justify-between text-xs pt-3 mt-2 border-t border-border">
              <span className="text-tx-3">총 <span className="num text-tx-2">{sorted.length}</span>종목</span>
              <div className="flex items-center gap-3">
                <button onClick={() => setPage((p) => Math.max(1, p - 1))} disabled={page <= 1} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">이전</button>
                <span className="num text-tx-2">{page} / {totalPages}</span>
                <button onClick={() => setPage((p) => Math.min(totalPages, p + 1))} disabled={page >= totalPages} className="text-tx-3 hover:text-tx transition-colors disabled:opacity-30 px-1">다음</button>
              </div>
            </div>
          )}
        </>
      )}
    </Card>
  );
}

export default TodaySummary;
