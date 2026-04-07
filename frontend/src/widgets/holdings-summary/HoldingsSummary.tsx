import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import { Card } from "@/shared/ui/Card";
import { EmptyState } from "@/shared/ui/EmptyState";
import { portfolioApi } from "@/entities/portfolio/api";
import { formatKrw, formatPercent } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";
import { getStrategyLabel, getStrategyColor } from "@/shared/lib/strategy-label";

export function HoldingsSummary() {
  const { data } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const items = data?.items ?? [];

  return (
    <Card title="보유 종목" className="h-full">
      {!items.length ? (
        <EmptyState icon="💼" message="보유 종목 없음" description="매수가 체결되면 표시됩니다" className="py-6" />
      ) : (
        <div className="space-y-1.5">
          {items.slice(0, 5).map((h) => {
            const plClass = getPnlClass(h.profitLoss, "text-tx-3");
            return (
              <Link key={h.stockCode} to={`/stocks/${h.stockCode}`} className="flex items-center justify-between py-1.5 px-3 rounded-lg bg-bg text-[13px] hover:bg-elevated transition-colors">
                <div className="min-w-0">
                  <span className="font-medium">{h.stockName}</span>
                  <span className="text-tx-3 text-xs ml-1.5 num">{h.stockCode}</span>
                  {h.strategyType && <span className={`text-[10px] font-medium ml-1.5 ${getStrategyColor(h.strategyType)}`}>{getStrategyLabel(h.strategyType)}</span>}
                </div>
                <div className="flex items-center gap-2 num text-xs shrink-0 ml-2">
                  <span className="text-tx-2">{h.quantity}주</span>
                  <span className="text-tx-3">{formatKrw(h.currentPrice)}</span>
                  <span className={`font-medium ${plClass}`}>
                    {h.profitLoss > 0 ? "+" : ""}{formatKrw(h.profitLoss)}
                    <span className="ml-1">{formatPercent(h.profitRate)}</span>
                  </span>
                </div>
              </Link>
            );
          })}
          {items.length > 5 && (
            <p className="text-xs text-tx-3 text-center pt-1">외 {items.length - 5}종목</p>
          )}
        </div>
      )}
    </Card>
  );
}

export default HoldingsSummary;
