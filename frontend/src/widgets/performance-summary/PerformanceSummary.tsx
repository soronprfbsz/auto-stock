import { useQuery } from "@tanstack/react-query";
import { BarChart3, Target, TrendingUp } from "lucide-react";
import { portfolioApi } from "@/entities/portfolio/api";
import { tradeApi } from "@/entities/trade/api";
import { Card } from "@/shared/ui/Card";
import { formatKrw } from "@/shared/lib/format-number";

export function PerformanceSummary() {
  const { data: stats } = useQuery({
    queryKey: ["trades", "stats"],
    queryFn: () => tradeApi.getStats().then((r) => r.data),
    refetchInterval: 60_000,
  });

  const { data: balanceData } = useQuery({
    queryKey: ["portfolio", "balance"],
    queryFn: () => portfolioApi.getBalance().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const totalTrades = stats?.totalTrades ?? 0;
  const winRate = stats?.winRate ?? 0;

  // 총 손익 = KIS 순자산 - 초기자금 (PortfolioSummary와 동일 로직)
  const initialCapital = balanceData?.initialCapital ?? 0;
  const netAsset = balanceData?.netAsset ?? 0;
  const totalProfit = initialCapital > 0 ? netAsset - initialCapital : 0;

  const isEmpty = totalTrades === 0 && totalProfit === 0;

  if (isEmpty) {
    return (
      <Card title="매매 성과">
        <p className="text-sm text-tx-3 text-center py-4">
          아직 매매 이력이 없습니다
        </p>
      </Card>
    );
  }

  const winRateColor = winRate >= 50 ? "c-up" : "c-down";
  const profitColor =
    totalProfit > 0 ? "c-up" : totalProfit < 0 ? "c-down" : "text-tx-1";

  return (
    <Card title="매매 성과">
      <div className="grid grid-cols-3 gap-4">
        {/* 총 거래 */}
        <div className="flex items-start gap-3">
          <div className="p-2 rounded-lg bg-elevated">
            <BarChart3 className="w-4 h-4 text-tx-3" />
          </div>
          <div>
            <p className="text-xs text-tx-3 mb-1">총 거래</p>
            <p className="text-lg font-bold num">
              {totalTrades}
              <span className="text-sm font-normal text-tx-3 ml-1">건</span>
            </p>
          </div>
        </div>

        {/* 승률 */}
        <div className="flex items-start gap-3">
          <div className="p-2 rounded-lg bg-elevated">
            <Target className="w-4 h-4 text-tx-3" />
          </div>
          <div>
            <p className="text-xs text-tx-3 mb-1">승률</p>
            <p className={`text-lg font-bold num ${winRateColor}`}>
              {winRate.toFixed(1)}%
            </p>
          </div>
        </div>

        {/* 총 손익 */}
        <div className="flex items-start gap-3">
          <div className="p-2 rounded-lg bg-elevated">
            <TrendingUp className="w-4 h-4 text-tx-3" />
          </div>
          <div>
            <p className="text-xs text-tx-3 mb-1">총손익</p>
            <p className={`text-lg font-bold num ${profitColor}`}>
              {formatKrw(totalProfit)}
            </p>
          </div>
        </div>

      </div>
    </Card>
  );
}

export default PerformanceSummary;
