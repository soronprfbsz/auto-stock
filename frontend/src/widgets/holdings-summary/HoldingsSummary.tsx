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
    <Card title="보유 종목" className="h-full [&>div:last-child]:pt-0 [&>div:last-child]:px-4 [&>div:last-child]:md:px-5 [&>div:last-child]:pb-3">
      {!items.length ? (
        <EmptyState icon="💼" message="보유 종목 없음" description="매수가 체결되면 표시됩니다" className="py-6" />
      ) : (
        <>
          <div className="max-h-[270px] overflow-y-auto overflow-x-hidden divide-y divide-border">
            {items.map((h) => {
              const plClass = getPnlClass(h.profitLoss, "text-tx-3");
              return (
                <Link
                  key={h.stockCode}
                  to={`/stocks/${h.stockCode}`}
                  className="flex items-center justify-between py-2 hover:bg-elevated/50 transition-colors rounded"
                >
                  <div className="min-w-0">
                    <div className="flex items-center gap-1.5">
                      <span className="text-[13px] font-medium text-tx">{h.stockName}</span>
                      {h.strategyType && (
                        <span className={`text-[10px] font-medium ${getStrategyColor(h.strategyType)}`}>
                          {getStrategyLabel(h.strategyType)}
                        </span>
                      )}
                    </div>
                    <div className="text-[11px] text-tx-3 num mt-0.5">{h.stockCode}</div>
                  </div>
                  <div className="text-right shrink-0 ml-4">
                    <div className={`text-[13px] font-semibold num ${plClass}`}>
                      {formatPercent(h.profitRate)}
                    </div>
                    <div className="text-[11px] text-tx-3 num mt-0.5">
                      {formatKrw(h.currentPrice * h.quantity)}
                    </div>
                  </div>
                </Link>
              );
            })}
          </div>
          {items.length > 5 && (
            <div className="text-xs text-tx-3 pt-2 mt-1 border-t border-border text-center">
              총 <span className="num text-tx-2">{items.length}</span>종목
            </div>
          )}
        </>
      )}
    </Card>
  );
}

export default HoldingsSummary;
