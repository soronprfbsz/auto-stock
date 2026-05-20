import { useQuery } from "@tanstack/react-query";
import { portfolioApi } from "@/entities/portfolio";
import { Card } from "@/shared/ui/Card";
import { Spinner } from "@/shared/ui/Spinner";
import { formatKrw, formatSignedKrwWithRate } from "@/shared/lib/format-number";
import { getPnlClass } from "@/shared/lib/pnl-color";

export function PerformanceSummary() {
  const { data: todayData, isLoading } = useQuery({
    queryKey: ["portfolio", "today-trades"],
    queryFn: () => portfolioApi.getTodayTrades().then((r) => r.data),
    refetchInterval: 30_000,
  });

  const buyCount = todayData?.buyCount ?? 0;
  const sellCount = todayData?.sellCount ?? 0;
  const buyAmount = todayData?.buyAmount ?? 0;
  const sellAmount = todayData?.sellAmount ?? 0;
  const totalCount = todayData?.totalCount ?? 0;
  const realizedProfit = todayData?.realizedProfit ?? 0;
  const realizedProfitRate = todayData?.realizedProfitRate ?? 0;
  const profitColor = getPnlClass(realizedProfit, "text-text-2");

  if (isLoading) {
    return (
      <Card title="오늘 거래 요약">
        <Spinner />
      </Card>
    );
  }

  return (
    <Card title="오늘 거래 요약">
      <div className="grid grid-cols-2 md:grid-cols-4 gap-x-6 gap-y-4">
        {/* 당일 거래 */}
        <div>
          <p className="text-[11px] text-text-3 mb-1">거래</p>
          <p className="text-base font-bold num">
            {totalCount}<span className="text-xs font-normal text-text-3 ml-0.5">건</span>
          </p>
          <p className="text-[11px] text-text-3 mt-0.5">
            매수 {buyCount} · 매도 {sellCount}
          </p>
        </div>

        {/* 매수금 */}
        <div>
          <p className="text-[11px] text-text-3 mb-1">매수금</p>
          <p className="text-base font-bold num">{formatKrw(buyAmount)}</p>
        </div>

        {/* 매도금 */}
        <div>
          <p className="text-[11px] text-text-3 mb-1">매도금</p>
          <p className="text-base font-bold num">{formatKrw(sellAmount)}</p>
        </div>

        {/* 오늘 실현손익 */}
        <div>
          <p className="text-[11px] text-text-3 mb-1">손익</p>
          <p className={`text-base font-bold num ${profitColor}`}>
            {formatSignedKrwWithRate(realizedProfit, realizedProfitRate)}
          </p>
        </div>
      </div>
    </Card>
  );
}

export default PerformanceSummary;
