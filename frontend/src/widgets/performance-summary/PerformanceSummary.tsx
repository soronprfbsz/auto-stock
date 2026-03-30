import { useQuery } from "@tanstack/react-query";
import { BarChart3, Target, TrendingUp, Brain } from "lucide-react";
import { tradeApi } from "@/entities/trade/api";
import { Card } from "@/shared/ui/Card";
import { formatKrw } from "@/shared/lib/format-number";

export function PerformanceSummary() {
  const { data, isError } = useQuery({
    queryKey: ["trades", "stats"],
    queryFn: () => tradeApi.getStats().then((r) => r.data),
    refetchInterval: 60_000,
  });

  const stats = data;
  const isEmpty = !stats || (stats.totalTrades === 0 && stats.totalOrders === 0 && !isError);

  if (isEmpty && !isError) {
    return (
      <Card title="매매 성과">
        <p className="text-sm text-tx-3 text-center py-4">
          아직 매매 이력이 없습니다
        </p>
      </Card>
    );
  }

  const totalTrades = stats?.totalTrades ?? 0;
  const totalOrders = stats?.totalOrders ?? 0;
  const winRate = stats?.winRate ?? 0;
  const totalProfit = stats?.totalProfit ?? 0;
  const aiAccuracy = stats?.aiAccuracy ?? 0;

  const winRateColor = winRate >= 50 ? "c-up" : "c-down";
  const profitColor =
    totalProfit > 0 ? "c-up" : totalProfit < 0 ? "c-down" : "text-tx-1";

  return (
    <Card title="매매 성과">
      <div className="grid grid-cols-2 xl:grid-cols-4 gap-4">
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
            <p className="text-[11px] text-tx-3 mt-0.5 opacity-60 num">주문 {totalOrders}건</p>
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

        {/* 총 수익 */}
        <div className="flex items-start gap-3">
          <div className="p-2 rounded-lg bg-elevated">
            <TrendingUp className="w-4 h-4 text-tx-3" />
          </div>
          <div>
            <p className="text-xs text-tx-3 mb-1">실현손익</p>
            <p className={`text-lg font-bold num ${profitColor}`}>
              {formatKrw(totalProfit)}
            </p>
          </div>
        </div>

        {/* AI 적중률 */}
        <div className="flex items-start gap-3">
          <div className="p-2 rounded-lg bg-gold/10">
            <Brain className="w-4 h-4 text-gold" />
          </div>
          <div>
            <p className="text-xs text-tx-3 mb-1">AI 적중률</p>
            <p className="text-lg font-bold num text-gold">
              {aiAccuracy.toFixed(1)}%
            </p>
          </div>
        </div>
      </div>
    </Card>
  );
}

export default PerformanceSummary;
